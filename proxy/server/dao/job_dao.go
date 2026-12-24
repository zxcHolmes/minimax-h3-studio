package dao

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"minimax-h3-proxy/internal/protocol"
	"minimax-h3-proxy/server/models"
)

// JobDAO manages job queue persistence and lease state transitions.
type JobDAO struct {
	db *sql.DB
}

// NewJobDAO returns a JobDAO backed by db.
func NewJobDAO(db *DB) *JobDAO {
	return &JobDAO{db: db.SQL}
}

// Create inserts a new queued job and its associated input upload records atomically.
func (d *JobDAO) Create(ctx context.Context, job *models.Job, uploads []models.Upload) error {
	if job.ID == "" {
		job.ID = newRandomID(6)
	}
	now := NowFloat()
	if job.CreatedAt == 0 {
		job.CreatedAt = now
	}
	job.UpdatedAt = now
	if job.Status == "" {
		job.Status = protocol.StatusQueued
	}
	if job.FormFields == nil {
		job.FormFields = map[string][]string{}
	}
	if job.InputFiles == nil {
		job.InputFiles = []protocol.InputFile{}
	}

	fieldsJSON, err := json.Marshal(job.FormFields)
	if err != nil {
		return err
	}
	inputsJSON, err := json.Marshal(job.InputFiles)
	if err != nil {
		return err
	}

	tx, err := d.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()

	_, err = tx.ExecContext(ctx, `
		INSERT INTO jobs (
			id, endpoint, source_job_id, source_studio_job_id, source_video_url,
			kind, prompt, form_fields_json, input_files_json,
			status, stage, progress, error, studio_job_id, studio_view_json,
			worker_id, lease_expires_at, cancel_requested,
			created_at, started_at, finished_at, updated_at
		) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
		job.ID, job.Endpoint, job.SourceJobID, job.SourceStudioJobID, job.SourceVideoURL,
		job.Kind, job.Prompt, string(fieldsJSON), string(inputsJSON),
		job.Status, job.Stage, job.Progress, job.Error, job.StudioJobID, nullableBytes(job.StudioView),
		job.WorkerID, job.LeaseExpiresAt, boolToInt(job.CancelRequested),
		job.CreatedAt, job.StartedAt, job.FinishedAt, job.UpdatedAt,
	)
	if err != nil {
		return err
	}

	for _, u := range uploads {
		if u.ID == "" {
			u.ID = newRandomID(8)
		}
		if u.CreatedAt == 0 {
			u.CreatedAt = now
		}
		_, err = tx.ExecContext(ctx, `
			INSERT INTO uploads (id, job_id, direction, category, filename, content_type, size, object_key, public_url, created_at)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			u.ID, u.JobID, u.Direction, u.Category, u.Filename, u.ContentType, u.Size, u.ObjectKey, u.PublicURL, u.CreatedAt,
		)
		if err != nil {
			return err
		}
	}

	return tx.Commit()
}

// Exists reports whether a job row exists.
func (d *JobDAO) Exists(ctx context.Context, id string) (bool, error) {
	var exists int
	err := d.db.QueryRowContext(ctx, `SELECT 1 FROM jobs WHERE id = ?`, id).Scan(&exists)
	if errors.Is(err, sql.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	return true, nil
}

// Get fetches a single job by ID.
func (d *JobDAO) Get(ctx context.Context, id string) (*models.Job, error) {
	row := d.db.QueryRowContext(ctx, `
		SELECT
			id, endpoint, source_job_id, source_studio_job_id, source_video_url,
			kind, prompt, form_fields_json, input_files_json,
			status, stage, progress, error, studio_job_id, studio_view_json,
			worker_id, lease_expires_at, cancel_requested,
			created_at, started_at, finished_at, updated_at
		FROM jobs WHERE id = ?`, id)
	job, err := scanJob(row)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, ErrNotFound
	}
	return job, err
}

// List returns jobs ordered newest first, with optional kind/status filtering and total count.
func (d *JobDAO) List(ctx context.Context, limit, offset int, kind, status string) ([]*models.Job, int, error) {
	var where []string
	var args []any

	if status != "" {
		where = append(where, "status = ?")
		args = append(args, status)
	}
	if kind != "" {
		if kind == "video" {
			where = append(where, "(kind = 'video' OR kind = 'upscale')")
		} else {
			where = append(where, "kind = ?")
			args = append(args, kind)
		}
	}

	clause := ""
	if len(where) > 0 {
		clause = " WHERE " + strings.Join(where, " AND ")
	}

	var total int
	if err := d.db.QueryRowContext(ctx, "SELECT COUNT(*) FROM jobs"+clause, args...).Scan(&total); err != nil {
		return nil, 0, err
	}

	query := `
		SELECT
			id, endpoint, source_job_id, source_studio_job_id, source_video_url,
			kind, prompt, form_fields_json, input_files_json,
			status, stage, progress, error, studio_job_id, studio_view_json,
			worker_id, lease_expires_at, cancel_requested,
			created_at, started_at, finished_at, updated_at
		FROM jobs` + clause + ` ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?`
	listArgs := append(append([]any{}, args...), limit, offset)
	rows, err := d.db.QueryContext(ctx, query, listArgs...)
	if err != nil {
		return nil, 0, err
	}
	defer rows.Close()

	var out []*models.Job
	for rows.Next() {
		job, err := scanJob(rows)
		if err != nil {
			return nil, 0, err
		}
		out = append(out, job)
	}
	return out, total, rows.Err()
}

// QueuePositions returns 1-based FIFO queue positions for all queued jobs.
func (d *JobDAO) QueuePositions(ctx context.Context) (map[string]int, error) {
	rows, err := d.db.QueryContext(ctx, `
		SELECT id FROM jobs
		WHERE status = ?
		ORDER BY created_at ASC, id ASC`, protocol.StatusQueued)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	positions := make(map[string]int)
	pos := 1
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		positions[id] = pos
		pos++
	}
	return positions, rows.Err()
}

// QueueCounts returns counts of queued and running jobs.
func (d *JobDAO) QueueCounts(ctx context.Context) (queued int, running int, err error) {
	rows, err := d.db.QueryContext(ctx, `
		SELECT status, COUNT(*) FROM jobs
		WHERE status IN (?, ?)
		GROUP BY status`, protocol.StatusQueued, protocol.StatusRunning)
	if err != nil {
		return 0, 0, err
	}
	defer rows.Close()

	for rows.Next() {
		var st string
		var cnt int
		if err := rows.Scan(&st, &cnt); err != nil {
			return 0, 0, err
		}
		switch st {
		case protocol.StatusQueued:
			queued = cnt
		case protocol.StatusRunning:
			running = cnt
		}
	}
	return queued, running, rows.Err()
}

// ClaimNext reclaims expired leases and claims the oldest queued job in FIFO order.
func (d *JobDAO) ClaimNext(ctx context.Context, workerID string, leaseTTL time.Duration) (*models.Job, error) {
	tx, err := d.db.BeginTx(ctx, nil)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback() }()

	nowUnix := time.Now().Unix()
	now := NowFloat()

	_, err = tx.ExecContext(ctx, `
		UPDATE jobs
		SET status = ?, worker_id = '', lease_expires_at = 0, updated_at = ?
		WHERE status = ? AND lease_expires_at > 0 AND lease_expires_at < ?`,
		protocol.StatusQueued, now, protocol.StatusRunning, nowUnix,
	)
	if err != nil {
		return nil, err
	}

	var id string
	err = tx.QueryRowContext(ctx, `
		SELECT id FROM jobs
		WHERE status = ?
		ORDER BY created_at ASC, id ASC
		LIMIT 1`, protocol.StatusQueued,
	).Scan(&id)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}

	leaseExpires := time.Now().Add(leaseTTL).Unix()
	_, err = tx.ExecContext(ctx, `
		UPDATE jobs
		SET status = ?, worker_id = ?, lease_expires_at = ?,
		    started_at = COALESCE(started_at, ?), updated_at = ?
		WHERE id = ? AND status = ?`,
		protocol.StatusRunning, workerID, leaseExpires, now, now, id, protocol.StatusQueued,
	)
	if err != nil {
		return nil, err
	}

	row := tx.QueryRowContext(ctx, `
		SELECT
			id, endpoint, source_job_id, source_studio_job_id, source_video_url,
			kind, prompt, form_fields_json, input_files_json,
			status, stage, progress, error, studio_job_id, studio_view_json,
			worker_id, lease_expires_at, cancel_requested,
			created_at, started_at, finished_at, updated_at
		FROM jobs WHERE id = ?`, id)
	job, err := scanJob(row)
	if err != nil {
		return nil, err
	}

	if err := tx.Commit(); err != nil {
		return nil, err
	}
	return job, nil
}

// Heartbeat extends a running job's lease, updates live progress, and reports cancel requests.
func (d *JobDAO) Heartbeat(ctx context.Context, id string, req protocol.HeartbeatRequest, leaseTTL time.Duration) (cancelRequested bool, leaseExpires int64, err error) {
	tx, err := d.db.BeginTx(ctx, nil)
	if err != nil {
		return false, 0, err
	}
	defer func() { _ = tx.Rollback() }()

	var status, workerID string
	var cancelInt int
	err = tx.QueryRowContext(ctx, `
		SELECT status, worker_id, cancel_requested FROM jobs WHERE id = ?`, id,
	).Scan(&status, &workerID, &cancelInt)
	if errors.Is(err, sql.ErrNoRows) {
		return false, 0, ErrNotFound
	}
	if err != nil {
		return false, 0, err
	}
	if status != protocol.StatusRunning {
		return cancelInt != 0 || status == protocol.StatusCanceled, 0, nil
	}
	if workerID != "" && req.WorkerID != "" && workerID != req.WorkerID {
		return false, 0, ErrConflict
	}

	leaseExpires = time.Now().Add(leaseTTL).Unix()
	now := NowFloat()
	_, err = tx.ExecContext(ctx, `
		UPDATE jobs
		SET lease_expires_at = ?,
		    studio_job_id = CASE WHEN ? != '' THEN ? ELSE studio_job_id END,
		    stage = CASE WHEN ? != '' THEN ? ELSE stage END,
		    progress = COALESCE(?, progress),
		    studio_view_json = COALESCE(?, studio_view_json),
		    updated_at = ?
		WHERE id = ?`,
		leaseExpires,
		req.StudioJobID, req.StudioJobID,
		req.Stage, req.Stage,
		req.Progress,
		nullableBytes(req.StudioView),
		now,
		id,
	)
	if err != nil {
		return false, 0, err
	}
	if err := tx.Commit(); err != nil {
		return false, 0, err
	}
	return cancelInt != 0, leaseExpires, nil
}

// Complete transitions a job into its terminal status (done, failed, or canceled).
func (d *JobDAO) Complete(ctx context.Context, id string, req protocol.CompleteRequest) error {
	switch req.Status {
	case protocol.StatusDone, protocol.StatusFailed, protocol.StatusCanceled:
	default:
		return fmt.Errorf("invalid terminal status %q", req.Status)
	}

	now := NowFloat()
	res, err := d.db.ExecContext(ctx, `
		UPDATE jobs
		SET status = ?,
		    error = ?,
		    studio_job_id = CASE WHEN ? != '' THEN ? ELSE studio_job_id END,
		    stage = CASE WHEN ? != '' THEN ? ELSE stage END,
		    progress = COALESCE(?, progress),
		    studio_view_json = COALESCE(?, studio_view_json),
		    lease_expires_at = 0,
		    finished_at = COALESCE(finished_at, ?),
		    updated_at = ?
		WHERE id = ?`,
		req.Status,
		req.Error,
		req.StudioJobID, req.StudioJobID,
		req.Stage, req.Stage,
		req.Progress,
		nullableBytes(req.StudioView),
		now,
		now,
		id,
	)
	if err != nil {
		return err
	}
	affected, err := res.RowsAffected()
	if err != nil {
		return err
	}
	if affected == 0 {
		return ErrNotFound
	}
	return nil
}

// Cancel cancels a queued job immediately or flags a running job for cancellation.
func (d *JobDAO) Cancel(ctx context.Context, id string) error {
	tx, err := d.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()

	var status string
	err = tx.QueryRowContext(ctx, `SELECT status FROM jobs WHERE id = ?`, id).Scan(&status)
	if errors.Is(err, sql.ErrNoRows) {
		return ErrNotFound
	}
	if err != nil {
		return err
	}

	now := NowFloat()
	switch status {
	case protocol.StatusQueued:
		_, err = tx.ExecContext(ctx, `
			UPDATE jobs
			SET status = ?, cancel_requested = 1, finished_at = ?, updated_at = ?
			WHERE id = ?`,
			protocol.StatusCanceled, now, now, id,
		)
	case protocol.StatusRunning:
		_, err = tx.ExecContext(ctx, `
			UPDATE jobs
			SET cancel_requested = 1, updated_at = ?
			WHERE id = ?`,
			now, id,
		)
	}
	if err != nil {
		return err
	}
	return tx.Commit()
}

// DeleteWithUploads removes a non-active job and all its upload records from SQLite atomically.
func (d *JobDAO) DeleteWithUploads(ctx context.Context, id string) error {
	tx, err := d.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()

	var status string
	err = tx.QueryRowContext(ctx, `SELECT status FROM jobs WHERE id = ?`, id).Scan(&status)
	if errors.Is(err, sql.ErrNoRows) {
		return ErrNotFound
	}
	if err != nil {
		return err
	}
	if status == protocol.StatusQueued || status == protocol.StatusRunning {
		return ErrConflict
	}

	if _, err := tx.ExecContext(ctx, `DELETE FROM uploads WHERE job_id = ?`, id); err != nil {
		return err
	}
	if _, err := tx.ExecContext(ctx, `DELETE FROM jobs WHERE id = ?`, id); err != nil {
		return err
	}
	return tx.Commit()
}

// ListExpiredFinishedIDs returns IDs of terminal jobs (done, failed, canceled)
// whose finish timestamp is at or before cutoff (Unix seconds).
func (d *JobDAO) ListExpiredFinishedIDs(ctx context.Context, cutoff float64) ([]string, error) {
	rows, err := d.db.QueryContext(ctx, `
		SELECT id FROM jobs
		WHERE status IN (?, ?, ?)
		  AND COALESCE(finished_at, updated_at) <= ?
		ORDER BY COALESCE(finished_at, updated_at) ASC, id ASC`,
		protocol.StatusDone, protocol.StatusFailed, protocol.StatusCanceled, cutoff,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var ids []string
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		ids = append(ids, id)
	}
	return ids, rows.Err()
}

type rowScanner interface {
	Scan(dest ...any) error
}

func scanJob(row rowScanner) (*models.Job, error) {
	var (
		j          models.Job
		fieldsRaw  string
		inputsRaw  string
		progress   sql.NullFloat64
		studioView sql.NullString
		cancelInt  int
		startedAt  sql.NullFloat64
		finishedAt sql.NullFloat64
	)
	err := row.Scan(
		&j.ID, &j.Endpoint, &j.SourceJobID, &j.SourceStudioJobID, &j.SourceVideoURL,
		&j.Kind, &j.Prompt, &fieldsRaw, &inputsRaw,
		&j.Status, &j.Stage, &progress, &j.Error, &j.StudioJobID, &studioView,
		&j.WorkerID, &j.LeaseExpiresAt, &cancelInt,
		&j.CreatedAt, &startedAt, &finishedAt, &j.UpdatedAt,
	)
	if err != nil {
		return nil, err
	}

	j.CancelRequested = cancelInt != 0
	if progress.Valid {
		v := progress.Float64
		j.Progress = &v
	}
	if studioView.Valid && studioView.String != "" {
		j.StudioView = json.RawMessage(studioView.String)
	}
	if startedAt.Valid {
		v := startedAt.Float64
		j.StartedAt = &v
	}
	if finishedAt.Valid {
		v := finishedAt.Float64
		j.FinishedAt = &v
	}

	j.FormFields = map[string][]string{}
	if fieldsRaw != "" {
		if err := json.Unmarshal([]byte(fieldsRaw), &j.FormFields); err != nil {
			return nil, fmt.Errorf("decode form_fields_json for job %s: %w", j.ID, err)
		}
	}
	j.InputFiles = []protocol.InputFile{}
	if inputsRaw != "" {
		if err := json.Unmarshal([]byte(inputsRaw), &j.InputFiles); err != nil {
			return nil, fmt.Errorf("decode input_files_json for job %s: %w", j.ID, err)
		}
	}
	return &j, nil
}
