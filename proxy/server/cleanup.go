package main

import (
	"context"
	"errors"
	"time"

	"minimax-h3-proxy/server/dao"
	apphandlers "minimax-h3-proxy/server/handlers"
)

// startCleanupLoop launches a background goroutine that periodically deletes
// finished jobs (and their bound R2 objects) older than retention.
// The returned channel closes once the goroutine exits after ctx is canceled.
func startCleanupLoop(ctx context.Context, app *apphandlers.App, retention, interval time.Duration) <-chan struct{} {
	done := make(chan struct{})
	if retention <= 0 || interval <= 0 {
		close(done)
		return done
	}

	if app.Logger != nil {
		app.Logger.Printf("INFO job cleanup scheduler started (retention=%s, interval=%s)", retention, interval)
	}

	go func() {
		defer close(done)

		runSweep := func() {
			deletedJobs, deletedFiles, err := cleanupExpiredJobs(ctx, app, retention)
			if err != nil {
				if ctx.Err() == nil && app.Logger != nil {
					app.Logger.Printf("WARN expired job cleanup failed: %v", err)
				}
				return
			}
			if deletedJobs > 0 && app.Logger != nil {
				app.Logger.Printf("INFO cleaned up %d expired job(s) and %d R2 file(s)", deletedJobs, deletedFiles)
			}
		}

		// Run once at startup to clear any jobs that expired while the server was stopped.
		runSweep()

		ticker := time.NewTicker(interval)
		defer ticker.Stop()

		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				runSweep()
			}
		}
	}()

	return done
}

// cleanupExpiredJobs removes all terminal jobs finished at least retention ago,
// deleting their bound R2 objects before removing the SQLite rows.
func cleanupExpiredJobs(ctx context.Context, app *apphandlers.App, retention time.Duration) (deletedJobs int, deletedFiles int, err error) {
	cutoff := dao.NowFloat() - retention.Seconds()
	ids, err := app.Jobs.ListExpiredFinishedIDs(ctx, cutoff)
	if err != nil {
		return 0, 0, err
	}

	for _, id := range ids {
		if ctx.Err() != nil {
			return deletedJobs, deletedFiles, ctx.Err()
		}

		uploads, err := app.Uploads.ListByJob(ctx, id)
		if err != nil {
			if app.Logger != nil {
				app.Logger.Printf("WARN cleanup: failed to load files for expired job %s: %v", id, err)
			}
			continue
		}

		// Delete from R2 first so transient storage failures keep SQLite rows intact for retry.
		r2Failed := false
		for _, u := range uploads {
			if err := app.Storage.Delete(ctx, u.ObjectKey); err != nil {
				if app.Logger != nil {
					app.Logger.Printf("WARN cleanup: failed to delete R2 object %q for job %s: %v", u.ObjectKey, id, err)
				}
				r2Failed = true
				break
			}
		}
		if r2Failed {
			continue
		}

		if err := app.Jobs.DeleteWithUploads(ctx, id); err != nil {
			if errors.Is(err, dao.ErrNotFound) || errors.Is(err, dao.ErrConflict) {
				continue
			}
			if app.Logger != nil {
				app.Logger.Printf("WARN cleanup: failed to delete expired job %s from SQLite: %v", id, err)
			}
			continue
		}

		deletedJobs++
		deletedFiles += len(uploads)
	}

	return deletedJobs, deletedFiles, nil
}
