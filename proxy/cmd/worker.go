package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"path"
	"strings"
	"time"

	"minimax-h3-proxy/internal/protocol"
)

// Worker polls the public proxy server, dispatches jobs to MiniMax-H3 Studio,
// uploads generated artifacts via /api/upload, and reports job completion.
type Worker struct {
	cfg    Config
	proxy  *ProxyClient
	studio *StudioClient
	logger *log.Logger
}

// NewWorker creates a Worker.
func NewWorker(cfg Config, logger *log.Logger) *Worker {
	if logger == nil {
		logger = log.Default()
	}
	return &Worker{
		cfg:    cfg,
		proxy:  NewProxyClient(cfg.ServerURL, cfg.APIKey),
		studio: NewStudioClient(cfg.StudioURL, cfg.StudioPassword),
		logger: logger,
	}
}

// Run loops until ctx is canceled.
func (w *Worker) Run(ctx context.Context) error {
	w.syncRegistration(ctx, true)

	regTicker := time.NewTicker(30 * time.Second)
	defer regTicker.Stop()

	go func() {
		for {
			select {
			case <-ctx.Done():
				return
			case <-regTicker.C:
				w.syncRegistration(ctx, false)
			}
		}
	}()

	for {
		if ctx.Err() != nil {
			return ctx.Err()
		}

		claimed, err := w.proxy.Claim(ctx, w.cfg.WorkerID)
		if err != nil {
			if ctx.Err() != nil {
				return ctx.Err()
			}
			w.logger.Printf("claim poll failed: %v", err)
			if !sleepCtx(ctx, w.cfg.PollInterval) {
				return ctx.Err()
			}
			continue
		}

		if claimed == nil {
			if !sleepCtx(ctx, w.cfg.PollInterval) {
				return ctx.Err()
			}
			continue
		}

		w.logger.Printf("claimed job %s (endpoint=%s, kind=%s)", claimed.ID, claimed.Endpoint, claimed.Kind)
		w.processJob(ctx, claimed)
	}
}

func (w *Worker) syncRegistration(ctx context.Context, includePresets bool) {
	health, err := w.studio.Health(ctx)
	if err != nil {
		w.logger.Printf("warning: failed to fetch Studio health from %s: %v", w.cfg.StudioURL, err)
	}
	var presets json.RawMessage
	if includePresets {
		p, err := w.studio.Presets(ctx)
		if err != nil {
			w.logger.Printf("warning: failed to fetch Studio presets from %s: %v", w.cfg.StudioURL, err)
		} else {
			presets = p
		}
	}
	req := protocol.WorkerRegisterRequest{
		WorkerID:      w.cfg.WorkerID,
		StudioURL:     w.cfg.StudioURL,
		StudioHealth:  health,
		StudioPresets: presets,
	}
	if err := w.proxy.Register(ctx, req); err != nil {
		w.logger.Printf("warning: failed to register worker with proxy server: %v", err)
	}
}

func (w *Worker) processJob(ctx context.Context, job *protocol.ClaimedJob) {
	studioJobID := job.StudioJobID
	if studioJobID == "" {
		snap, err := w.submitToStudio(ctx, job)
		if err != nil {
			w.logger.Printf("job %s submission to Studio failed: %v", job.ID, err)
			w.reportFailure(job.ID, "", err.Error())
			return
		}
		studioJobID = snap.ID
		w.logger.Printf("job %s submitted to Studio as %s", job.ID, studioJobID)

		if _, err := w.proxy.Heartbeat(ctx, job.ID, protocol.HeartbeatRequest{
			WorkerID:    w.cfg.WorkerID,
			StudioJobID: studioJobID,
			Stage:       snap.Stage,
			Progress:    snap.Progress,
			StudioView:  sanitizeInProgressView(snap.Raw),
		}); err != nil {
			w.logger.Printf("warning: initial heartbeat for job %s failed: %v", job.ID, err)
		}
	} else {
		w.logger.Printf("resuming job %s with existing Studio job %s", job.ID, studioJobID)
	}

	var (
		lastHeartbeat   = time.Now()
		lastStage       string
		cancelForwarded bool
	)

	for {
		if ctx.Err() != nil {
			w.logger.Printf("worker shutting down while tracking job %s (studio=%s); leaving lease to expire for recovery", job.ID, studioJobID)
			return
		}

		snap, err := w.studio.GetJob(ctx, studioJobID)
		if err != nil {
			w.logger.Printf("job %s: error polling Studio job %s: %v", job.ID, studioJobID, err)
			if statusErr, ok := err.(*httpStatusError); ok && statusErr.StatusCode == http.StatusNotFound {
				w.reportFailure(job.ID, studioJobID, "Studio job no longer exists")
				return
			}
			// Keep lease alive while waiting for transient Studio errors to clear.
			if time.Since(lastHeartbeat) >= w.cfg.HeartbeatInterval {
				_, _ = w.proxy.Heartbeat(ctx, job.ID, protocol.HeartbeatRequest{
					WorkerID:    w.cfg.WorkerID,
					StudioJobID: studioJobID,
				})
				lastHeartbeat = time.Now()
			}
			if !sleepCtx(ctx, w.cfg.StudioPollInterval) {
				return
			}
			continue
		}

		switch snap.Status {
		case protocol.StatusDone:
			w.finalizeDone(ctx, job, snap)
			return

		case protocol.StatusFailed:
			errMsg := snap.Error
			if errMsg == "" {
				errMsg = "MiniMax-H3 Studio job failed"
			}
			w.logger.Printf("job %s failed on Studio (%s): %s", job.ID, studioJobID, errMsg)
			if err := w.proxy.Complete(context.Background(), job.ID, protocol.CompleteRequest{
				WorkerID:    w.cfg.WorkerID,
				Status:      protocol.StatusFailed,
				Error:       errMsg,
				StudioJobID: studioJobID,
				Stage:       snap.Stage,
				Progress:    snap.Progress,
				StudioView:  sanitizeInProgressView(snap.Raw),
			}); err != nil {
				w.logger.Printf("error reporting failed job %s: %v", job.ID, err)
			}
			return

		case protocol.StatusCanceled:
			w.logger.Printf("job %s canceled on Studio (%s)", job.ID, studioJobID)
			if err := w.proxy.Complete(context.Background(), job.ID, protocol.CompleteRequest{
				WorkerID:    w.cfg.WorkerID,
				Status:      protocol.StatusCanceled,
				StudioJobID: studioJobID,
				Stage:       snap.Stage,
				Progress:    snap.Progress,
				StudioView:  sanitizeInProgressView(snap.Raw),
			}); err != nil {
				w.logger.Printf("error reporting canceled job %s: %v", job.ID, err)
			}
			return
		}

		// Still queued or running on Studio: renew lease & check for cancel requests.
		if time.Since(lastHeartbeat) >= w.cfg.HeartbeatInterval || snap.Stage != lastStage {
			hb, err := w.proxy.Heartbeat(ctx, job.ID, protocol.HeartbeatRequest{
				WorkerID:    w.cfg.WorkerID,
				StudioJobID: studioJobID,
				Stage:       snap.Stage,
				Progress:    snap.Progress,
				StudioView:  sanitizeInProgressView(snap.Raw),
			})
			if err != nil {
				w.logger.Printf("warning: heartbeat for job %s failed: %v", job.ID, err)
			} else {
				lastHeartbeat = time.Now()
				lastStage = snap.Stage
				if hb.CancelRequested && !cancelForwarded {
					w.logger.Printf("forwarding cancel request for job %s to Studio job %s", job.ID, studioJobID)
					if cerr := w.studio.CancelJob(ctx, studioJobID); cerr != nil {
						w.logger.Printf("warning: failed to cancel Studio job %s: %v", studioJobID, cerr)
					} else {
						cancelForwarded = true
					}
				}
			}
		}

		if !sleepCtx(ctx, w.cfg.StudioPollInterval) {
			return
		}
	}
}

func (w *Worker) submitToStudio(ctx context.Context, job *protocol.ClaimedJob) (*StudioJobSnapshot, error) {
	// Upscale of an existing job: try Studio's job-id upscale route first, then fall back to /api/upscale with the uploaded video.
	if job.SourceJobID != "" {
		if job.SourceStudioJobID != "" {
			snap, err := w.studio.SubmitMultipart(ctx, "/api/jobs/"+job.SourceStudioJobID+"/upscale", job.FormFields, nil)
			if err == nil {
				return snap, nil
			}
			var httpErr *httpStatusError
			if !errors.As(err, &httpErr) || httpErr.StatusCode != http.StatusNotFound || job.SourceVideoURL == "" {
				return nil, err
			}
			w.logger.Printf("job %s: source Studio job %s not found; falling back to /api/upscale with proxy video", job.ID, job.SourceStudioJobID)
		}
		if job.SourceVideoURL != "" {
			tmpPath, ct, err := w.downloadProxyFileToTemp(ctx, job.SourceVideoURL)
			if err != nil {
				return nil, fmt.Errorf("download source video %s: %w", job.SourceVideoURL, err)
			}
			defer os.Remove(tmpPath)
			files := []LocalUploadFile{{
				Field:       "video",
				Filename:    path.Base(job.SourceVideoURL),
				ContentType: ct,
				Path:        tmpPath,
			}}
			return w.studio.SubmitMultipart(ctx, "/api/upscale", job.FormFields, files)
		}
		return nil, errors.New("upscale job has neither source Studio job ID nor source video URL")
	}

	endpoint := job.Endpoint
	if endpoint == "" {
		endpoint = "/api/jobs"
	}

	localFiles := make([]LocalUploadFile, 0, len(job.InputFiles))
	defer func() {
		for _, lf := range localFiles {
			_ = os.Remove(lf.Path)
		}
	}()

	for _, inp := range job.InputFiles {
		fetchURL := inp.APIURL
		if fetchURL == "" {
			fetchURL = inp.URL
		}
		tmpPath, ct, err := w.downloadProxyFileToTemp(ctx, fetchURL)
		if err != nil {
			return nil, fmt.Errorf("download input file %s (%s): %w", inp.Field, inp.Filename, err)
		}
		if inp.ContentType != "" {
			ct = inp.ContentType
		}
		localFiles = append(localFiles, LocalUploadFile{
			Field:       inp.Field,
			Filename:    inp.Filename,
			ContentType: ct,
			Path:        tmpPath,
		})
	}

	return w.studio.SubmitMultipart(ctx, endpoint, job.FormFields, localFiles)
}

func (w *Worker) downloadProxyFileToTemp(ctx context.Context, relURL string) (string, string, error) {
	rc, ct, err := w.proxy.DownloadFile(ctx, relURL)
	if err != nil {
		return "", "", err
	}
	defer rc.Close()

	tmp, err := os.CreateTemp("", "h3-proxy-in-*")
	if err != nil {
		return "", "", err
	}
	tmpPath := tmp.Name()
	if _, err := io.Copy(tmp, rc); err != nil {
		_ = tmp.Close()
		_ = os.Remove(tmpPath)
		return "", "", err
	}
	if err := tmp.Close(); err != nil {
		_ = os.Remove(tmpPath)
		return "", "", err
	}
	return tmpPath, ct, nil
}

func (w *Worker) finalizeDone(ctx context.Context, job *protocol.ClaimedJob, snap *StudioJobSnapshot) {
	// Keep renewing lease while uploading output artifacts back to the public proxy server.
	hbCtx, stopHB := context.WithCancel(ctx)
	defer stopHB()
	go func() {
		ticker := time.NewTicker(w.cfg.HeartbeatInterval)
		defer ticker.Stop()
		for {
			select {
			case <-hbCtx.Done():
				return
			case <-ticker.C:
				_, _ = w.proxy.Heartbeat(hbCtx, job.ID, protocol.HeartbeatRequest{
					WorkerID:    w.cfg.WorkerID,
					StudioJobID: snap.ID,
					Stage:       "uploading",
				})
			}
		}
	}()

	rewritten, err := w.uploadAndRewriteOutputs(ctx, job.ID, snap.Raw)
	if err != nil {
		w.logger.Printf("job %s: failed uploading output artifacts to proxy server: %v", job.ID, err)
		w.reportFailure(job.ID, snap.ID, fmt.Sprintf("failed uploading generated output: %v", err))
		return
	}

	if err := w.proxy.Complete(context.Background(), job.ID, protocol.CompleteRequest{
		WorkerID:    w.cfg.WorkerID,
		Status:      protocol.StatusDone,
		StudioJobID: snap.ID,
		Stage:       "done",
		Progress:    snap.Progress,
		StudioView:  rewritten,
	}); err != nil {
		w.logger.Printf("error reporting completed job %s: %v", job.ID, err)
		return
	}
	w.logger.Printf("job %s completed and synced to proxy server (studio=%s)", job.ID, snap.ID)
}

func (w *Worker) uploadAndRewriteOutputs(ctx context.Context, proxyJobID string, raw json.RawMessage) (json.RawMessage, error) {
	var view map[string]any
	if err := json.Unmarshal(raw, &view); err != nil {
		return nil, fmt.Errorf("decode Studio job view: %w", err)
	}

	uploadedMap := make(map[string]string)
	uploadPath := func(studioURL string) (string, error) {
		if !strings.HasPrefix(studioURL, "/files/") {
			return studioURL, nil
		}
		if existing, ok := uploadedMap[studioURL]; ok {
			return existing, nil
		}

		rc, ct, err := w.studio.DownloadFile(ctx, studioURL)
		if err != nil {
			return "", fmt.Errorf("download %s from Studio: %w", studioURL, err)
		}

		trimmed := strings.TrimPrefix(studioURL, "/files/")
		category := path.Dir(trimmed)
		if category == "." || category == "/" {
			category = "outputs"
		}
		filename := path.Base(trimmed)

		// Spill downloaded output to a local temp file so we can transcode huge WAVs -> MP3
		// and retry transient 502/503/504 upload errors without re-running Studio GPU inference.
		tmpFile, err := os.CreateTemp("", "h3-proxy-out-*"+path.Ext(filename))
		if err != nil {
			_ = rc.Close()
			return "", fmt.Errorf("create temp file for %s: %w", studioURL, err)
		}
		tmpPath := tmpFile.Name()
		origSize, copyErr := io.Copy(tmpFile, rc)
		_ = rc.Close()
		_ = tmpFile.Close()
		if copyErr != nil {
			_ = os.Remove(tmpPath)
			return "", fmt.Errorf("buffer %s from Studio: %w", studioURL, copyErr)
		}
		defer os.Remove(tmpPath)

		uploadLocalPath := tmpPath
		if strings.HasSuffix(strings.ToLower(filename), ".wav") {
			if mp3Path, tErr := transcodeWavToMP3(ctx, tmpPath); tErr != nil {
				w.logger.Printf("job %s: warning: wav->mp3 transcode skipped for %s (%v); uploading original wav", proxyJobID, filename, tErr)
			} else {
				defer os.Remove(mp3Path)
				if mp3Info, sErr := os.Stat(mp3Path); sErr == nil {
					w.logger.Printf("job %s: transcoded %s (%d bytes) -> mp3 (%d bytes)", proxyJobID, filename, origSize, mp3Info.Size())
				}
				uploadLocalPath = mp3Path
				filename = strings.TrimSuffix(filename, path.Ext(filename)) + ".mp3"
				ct = "audio/mpeg"
			}
		}

		const maxAttempts = 3
		var (
			resp      *protocol.UploadResponse
			uploadErr error
		)
		for attempt := 1; attempt <= maxAttempts; attempt++ {
			f, openErr := os.Open(uploadLocalPath)
			if openErr != nil {
				return "", fmt.Errorf("open output file %s: %w", uploadLocalPath, openErr)
			}
			resp, uploadErr = w.proxy.UploadFile(ctx, proxyJobID, category, filename, ct, f)
			_ = f.Close()
			if uploadErr == nil {
				break
			}
			if attempt < maxAttempts && isRetryableUploadError(uploadErr) {
				backoff := time.Duration(attempt*2) * time.Second
				w.logger.Printf("job %s: upload %s attempt %d/%d failed (%v); retrying in %s",
					proxyJobID, filename, attempt, maxAttempts, uploadErr, backoff)
				if !sleepCtx(ctx, backoff) {
					return "", ctx.Err()
				}
				continue
			}
			break
		}
		if uploadErr != nil {
			return "", fmt.Errorf("upload %s to proxy server: %w", studioURL, uploadErr)
		}
		w.logger.Printf("job %s: uploaded %s -> %s (%d bytes)", proxyJobID, studioURL, resp.URL, resp.Size)
		uploadedMap[studioURL] = resp.URL
		return resp.URL, nil
	}

	// Top-level output URL fields from MiniMax-H3 Studio's job_view().
	for _, key := range []string{"video_url", "picture_url", "audio_url", "model_3d_url", "thumb_url"} {
		if val, ok := view[key].(string); ok && strings.HasPrefix(val, "/files/") {
			newURL, err := uploadPath(val)
			if err != nil {
				return nil, err
			}
			view[key] = newURL
		}
	}

	// Transcript export URLs map.
	if transcripts, ok := view["transcript_urls"].(map[string]any); ok {
		for k, v := range transcripts {
			if s, ok := v.(string); ok && strings.HasPrefix(s, "/files/") {
				newURL, err := uploadPath(s)
				if err != nil {
					return nil, err
				}
				transcripts[k] = newURL
			}
		}
	}

	// Vision masks and object crops.
	if vision, ok := view["vision"].(map[string]any); ok {
		for _, key := range []string{"mask_url", "json_url"} {
			if s, ok := vision[key].(string); ok && strings.HasPrefix(s, "/files/") {
				newURL, err := uploadPath(s)
				if err != nil {
					return nil, err
				}
				vision[key] = newURL
			}
		}
		if objs, ok := vision["objects"].([]any); ok {
			for _, item := range objs {
				obj, ok := item.(map[string]any)
				if !ok {
					continue
				}
				for _, key := range []string{"mask_url", "picture_url"} {
					if s, ok := obj[key].(string); ok && strings.HasPrefix(s, "/files/") {
						newURL, err := uploadPath(s)
						if err != nil {
							return nil, err
						}
						obj[key] = newURL
					}
				}
			}
		}
	}

	// Drop Studio-local input upload URLs so server's buildJobView populates the proxy's input URLs instead.
	stripLocalInputURLs(view)

	out, err := json.Marshal(view)
	if err != nil {
		return nil, err
	}
	return json.RawMessage(out), nil
}

func sanitizeInProgressView(raw json.RawMessage) json.RawMessage {
	if len(raw) == 0 {
		return nil
	}
	var view map[string]any
	if err := json.Unmarshal(raw, &view); err != nil {
		return nil
	}
	stripLocalInputURLs(view)
	// Do not expose Studio-local output URLs before they are uploaded to the proxy server.
	for _, key := range []string{"video_url", "picture_url", "audio_url", "model_3d_url", "thumb_url"} {
		if s, ok := view[key].(string); ok && strings.HasPrefix(s, "/files/") {
			view[key] = nil
		}
	}
	out, err := json.Marshal(view)
	if err != nil {
		return nil
	}
	return json.RawMessage(out)
}

func stripLocalInputURLs(view map[string]any) {
	for _, key := range []string{
		"image_url", "last_image_url", "guide_audio_url",
		"input_media_url", "reference_audio_url", "ref_urls", "ref_video_urls",
	} {
		delete(view, key)
	}
}

func (w *Worker) reportFailure(jobID, studioJobID, errMsg string) {
	if err := w.proxy.Complete(context.Background(), jobID, protocol.CompleteRequest{
		WorkerID:    w.cfg.WorkerID,
		Status:      protocol.StatusFailed,
		Error:       errMsg,
		StudioJobID: studioJobID,
	}); err != nil {
		w.logger.Printf("error reporting failure for job %s: %v", jobID, err)
	}
}

func sleepCtx(ctx context.Context, d time.Duration) bool {
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return false
	case <-t.C:
		return true
	}
}
