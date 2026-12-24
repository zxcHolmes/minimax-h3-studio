package handlers

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"mime"
	"net/http"
	"strconv"
	"strings"

	"github.com/gorilla/mux"

	"minimax-h3-proxy/internal/protocol"
	"minimax-h3-proxy/server/dao"
	"minimax-h3-proxy/server/models"
	"minimax-h3-proxy/server/storage"
)

// CreateJob enqueues a MiniMax-H3 Studio generation request and uploads any input files to R2.
func (a *App) CreateJob(w http.ResponseWriter, r *http.Request) {
	jobID := storage.NewRandomID(6)
	fields, inputFiles, uploads, err := a.parseSubmission(w, r, jobID)
	if err != nil {
		if a.Logger != nil {
			a.Logger.Printf("WARN invalid job submission: %v", err)
		}
		RespondWithError(w, err.Error())
		return
	}

	kind := firstField(fields, "kind")
	if kind == "" {
		kind = "video"
	}
	prompt := strings.TrimSpace(firstField(fields, "prompt"))

	job := &models.Job{
		ID:         jobID,
		Endpoint:   "/api/jobs",
		Kind:       kind,
		Prompt:     prompt,
		FormFields: fields,
		InputFiles: inputFiles,
		Status:     protocol.StatusQueued,
	}
	if err := a.Jobs.Create(r.Context(), job, uploads); err != nil {
		a.cleanupR2Uploads(context.Background(), uploads)
		a.respondInternalError(w, "failed to enqueue job", err)
		return
	}

	positions, err := a.Jobs.QueuePositions(r.Context())
	if err != nil {
		a.respondInternalError(w, "failed to read queue position", err)
		return
	}
	RespondWithJSON(w, buildJobView(job, positions))
}

// UpscaleUpload enqueues a video upscale job from an uploaded video file.
func (a *App) UpscaleUpload(w http.ResponseWriter, r *http.Request) {
	jobID := storage.NewRandomID(6)
	fields, inputFiles, uploads, err := a.parseSubmission(w, r, jobID)
	if err != nil {
		if a.Logger != nil {
			a.Logger.Printf("WARN invalid upscale upload: %v", err)
		}
		RespondWithError(w, err.Error())
		return
	}

	hasVideo := false
	for _, f := range inputFiles {
		if f.Field == "video" {
			hasVideo = true
			break
		}
	}
	if !hasVideo {
		a.cleanupR2Uploads(context.Background(), uploads)
		RespondWithError(w, "video file is required")
		return
	}

	prompt := strings.TrimSpace(firstField(fields, "prompt"))
	if prompt == "" {
		prompt = "Uploaded video"
	}

	job := &models.Job{
		ID:         jobID,
		Endpoint:   "/api/upscale",
		Kind:       "upscale",
		Prompt:     prompt,
		FormFields: fields,
		InputFiles: inputFiles,
		Status:     protocol.StatusQueued,
	}
	if err := a.Jobs.Create(r.Context(), job, uploads); err != nil {
		a.cleanupR2Uploads(context.Background(), uploads)
		a.respondInternalError(w, "failed to enqueue upscale job", err)
		return
	}

	positions, err := a.Jobs.QueuePositions(r.Context())
	if err != nil {
		a.respondInternalError(w, "failed to read queue position", err)
		return
	}
	RespondWithJSON(w, buildJobView(job, positions))
}

// UpscaleJob enqueues an upscale of a previously finished video job.
func (a *App) UpscaleJob(w http.ResponseWriter, r *http.Request) {
	sourceID := mux.Vars(r)["id"]
	source, err := a.Jobs.Get(r.Context(), sourceID)
	if errors.Is(err, dao.ErrNotFound) {
		RespondWithError(w, "source job not found")
		return
	}
	if err != nil {
		a.respondInternalError(w, "failed to load source job", err)
		return
	}
	if source.Status != protocol.StatusDone {
		RespondWithError(w, "only finished videos can be upscaled")
		return
	}

	sourceVideoURL := extractStringField(source.StudioView, "video_url")
	sourceUploads, err := a.Uploads.ListByJob(r.Context(), sourceID)
	if err == nil {
		for _, u := range sourceUploads {
			if u.Direction == protocol.DirectionOutput && (u.PublicURL == sourceVideoURL || u.Category == "videos") {
				sourceVideoURL = "/api/files/" + u.ID
				break
			}
		}
	}
	if source.StudioJobID == "" && sourceVideoURL == "" {
		RespondWithError(w, "source job has no video available to upscale")
		return
	}

	jobID := storage.NewRandomID(6)
	fields, inputFiles, uploads, err := a.parseSubmission(w, r, jobID)
	if err != nil {
		RespondWithError(w, err.Error())
		return
	}

	job := &models.Job{
		ID:                jobID,
		Endpoint:          "/api/jobs/" + sourceID + "/upscale",
		SourceJobID:       sourceID,
		SourceStudioJobID: source.StudioJobID,
		SourceVideoURL:    sourceVideoURL,
		Kind:              "upscale",
		Prompt:            source.Prompt,
		FormFields:        fields,
		InputFiles:        inputFiles,
		Status:            protocol.StatusQueued,
	}
	if err := a.Jobs.Create(r.Context(), job, uploads); err != nil {
		a.cleanupR2Uploads(context.Background(), uploads)
		a.respondInternalError(w, "failed to enqueue upscale job", err)
		return
	}

	positions, err := a.Jobs.QueuePositions(r.Context())
	if err != nil {
		a.respondInternalError(w, "failed to read queue position", err)
		return
	}
	RespondWithJSON(w, buildJobView(job, positions))
}

// ListJobs returns paginated jobs supporting both page/page_size and limit/offset.
func (a *App) ListJobs(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	hasPage := q.Has("page") || q.Has("page_size")

	var (
		limit    = 20
		offset   = 0
		page     = 1
		pageSize = 20
	)
	if hasPage {
		if raw := strings.TrimSpace(q.Get("page")); raw != "" {
			v, err := strconv.Atoi(raw)
			if err != nil || v < 1 {
				RespondWithError(w, "page must be a positive integer")
				return
			}
			page = v
		}
		if raw := strings.TrimSpace(q.Get("page_size")); raw != "" {
			v, err := strconv.Atoi(raw)
			if err != nil || v < 1 {
				RespondWithError(w, "page_size must be a positive integer")
				return
			}
			if v > 500 {
				v = 500
			}
			pageSize = v
		}
		limit = pageSize
		offset = (page - 1) * pageSize
	} else {
		limit = 60
		if raw := strings.TrimSpace(q.Get("limit")); raw != "" {
			v, err := strconv.Atoi(raw)
			if err != nil {
				RespondWithError(w, "limit must be an integer")
				return
			}
			if v < 1 {
				v = 1
			}
			if v > 500 {
				v = 500
			}
			limit = v
		}
		if raw := strings.TrimSpace(q.Get("offset")); raw != "" {
			v, err := strconv.Atoi(raw)
			if err != nil || v < 0 {
				RespondWithError(w, "offset must be a non-negative integer")
				return
			}
			offset = v
		}
		pageSize = limit
		page = (offset / limit) + 1
	}

	kind := strings.TrimSpace(q.Get("kind"))
	status := strings.TrimSpace(q.Get("status"))

	jobs, total, err := a.Jobs.List(r.Context(), limit, offset, kind, status)
	if err != nil {
		a.respondInternalError(w, "failed to list jobs", err)
		return
	}
	positions, err := a.Jobs.QueuePositions(r.Context())
	if err != nil {
		a.respondInternalError(w, "failed to read queue positions", err)
		return
	}

	views := make([]map[string]any, 0, len(jobs))
	for _, j := range jobs {
		views = append(views, buildJobView(j, positions))
	}

	w.Header().Set("X-Total-Count", strconv.Itoa(total))
	RespondWithJSON(w, map[string]any{
		"list":      views,
		"total":     total,
		"page":      page,
		"page_size": pageSize,
	})
}

// GetJob returns a single job's status and R2 output URLs.
func (a *App) GetJob(w http.ResponseWriter, r *http.Request) {
	id := mux.Vars(r)["id"]
	job, err := a.Jobs.Get(r.Context(), id)
	if errors.Is(err, dao.ErrNotFound) {
		RespondWithError(w, "job not found")
		return
	}
	if err != nil {
		a.respondInternalError(w, "failed to load job", err)
		return
	}
	positions, err := a.Jobs.QueuePositions(r.Context())
	if err != nil {
		a.respondInternalError(w, "failed to read queue position", err)
		return
	}
	RespondWithJSON(w, buildJobView(job, positions))
}

// ListJobFiles lists all R2 files (both inputs and outputs) bound to a job.
func (a *App) ListJobFiles(w http.ResponseWriter, r *http.Request) {
	id := mux.Vars(r)["id"]
	exists, err := a.Jobs.Exists(r.Context(), id)
	if err != nil {
		a.respondInternalError(w, "failed to check job", err)
		return
	}
	if !exists {
		RespondWithError(w, "job not found")
		return
	}
	uploads, err := a.Uploads.ListByJob(r.Context(), id)
	if err != nil {
		a.respondInternalError(w, "failed to list job files", err)
		return
	}
	resp := make([]protocol.UploadResponse, 0, len(uploads))
	for _, u := range uploads {
		resp = append(resp, u.ToProtocol())
	}
	RespondWithJSON(w, resp)
}

// CancelJob cancels a queued job immediately or requests cancellation for a running job.
func (a *App) CancelJob(w http.ResponseWriter, r *http.Request) {
	id := mux.Vars(r)["id"]
	err := a.Jobs.Cancel(r.Context(), id)
	if errors.Is(err, dao.ErrNotFound) {
		RespondWithError(w, "job not found")
		return
	}
	if err != nil {
		a.respondInternalError(w, "failed to cancel job", err)
		return
	}
	RespondWithMessage(w, "job canceled")
}

// DeleteJob deletes all R2 objects bound to the job (inputs and outputs) and removes the SQLite records.
func (a *App) DeleteJob(w http.ResponseWriter, r *http.Request) {
	ctx := r.Context()
	id := mux.Vars(r)["id"]

	job, err := a.Jobs.Get(ctx, id)
	if errors.Is(err, dao.ErrNotFound) {
		RespondWithError(w, "job not found")
		return
	}
	if err != nil {
		a.respondInternalError(w, "failed to load job", err)
		return
	}
	if job.Status == protocol.StatusQueued || job.Status == protocol.StatusRunning {
		RespondWithError(w, "cancel the job before deleting it")
		return
	}

	uploads, err := a.Uploads.ListByJob(ctx, id)
	if err != nil {
		a.respondInternalError(w, "failed to load job files", err)
		return
	}

	// Delete from R2 first so any transient R2 error keeps SQLite rows intact for a safe retry.
	for _, u := range uploads {
		if err := a.Storage.Delete(ctx, u.ObjectKey); err != nil {
			a.respondInternalError(w, "failed to delete job files from storage; please retry", err)
			return
		}
	}

	if err := a.Jobs.DeleteWithUploads(ctx, id); err != nil {
		if errors.Is(err, dao.ErrConflict) {
			RespondWithError(w, "cancel the job before deleting it")
			return
		}
		if errors.Is(err, dao.ErrNotFound) {
			RespondWithError(w, "job not found")
			return
		}
		a.respondInternalError(w, "failed to delete job", err)
		return
	}

	RespondWithJSON(w, map[string]any{
		"deleted_files": len(uploads),
	})
}

func (a *App) parseSubmission(w http.ResponseWriter, r *http.Request, jobID string) (map[string][]string, []protocol.InputFile, []models.Upload, error) {
	r.Body = http.MaxBytesReader(w, r.Body, a.Config.MaxUploadBytes)

	fields := make(map[string][]string)
	var inputFiles []protocol.InputFile
	var uploads []models.Upload

	ct := r.Header.Get("Content-Type")
	mediaType, _, _ := mime.ParseMediaType(ct)

	switch mediaType {
	case "multipart/form-data":
		if err := r.ParseMultipartForm(32 << 20); err != nil {
			return nil, nil, nil, errors.New("invalid multipart form payload")
		}
		defer func() {
			if r.MultipartForm != nil {
				_ = r.MultipartForm.RemoveAll()
			}
		}()
		for k, vals := range r.MultipartForm.Value {
			copied := make([]string, len(vals))
			copy(copied, vals)
			fields[k] = copied
		}
		for fieldName, fileHeaders := range r.MultipartForm.File {
			for _, fh := range fileHeaders {
				f, err := fh.Open()
				if err != nil {
					a.cleanupR2Uploads(context.Background(), uploads)
					return nil, nil, nil, errors.New("failed to read uploaded file")
				}
				tmpFile, size, sniffedCT, cleanup, spillErr := storage.SpillToTemp(f)
				_ = f.Close()
				if spillErr != nil {
					a.cleanupR2Uploads(context.Background(), uploads)
					return nil, nil, nil, errors.New("failed to process uploaded file")
				}

				safeName := storage.SanitizeFilename(fh.Filename)
				resolvedCT := chooseContentType(fh.Header.Get("Content-Type"), sniffedCT, safeName)
				objectKey := a.Storage.BuildKey("inputs", jobID, safeName)

				publicURL, putErr := a.Storage.Put(r.Context(), objectKey, tmpFile, size, resolvedCT)
				cleanup()
				if putErr != nil {
					if a.Logger != nil {
						a.Logger.Printf("ERROR R2 PutObject key=%s: %v", objectKey, putErr)
					}
					a.cleanupR2Uploads(context.Background(), uploads)
					return nil, nil, nil, errors.New("failed to store uploaded file")
				}

				uploadID := storage.NewRandomID(8)
				apiURL := "/api/files/" + uploadID
				inputFiles = append(inputFiles, protocol.InputFile{
					ID:          uploadID,
					Field:       fieldName,
					Filename:    safeName,
					ContentType: resolvedCT,
					Size:        size,
					ObjectKey:   objectKey,
					URL:         publicURL,
					APIURL:      apiURL,
				})
				uploads = append(uploads, models.Upload{
					ID:          uploadID,
					JobID:       jobID,
					Direction:   protocol.DirectionInput,
					Category:    fieldName,
					Filename:    safeName,
					ContentType: resolvedCT,
					Size:        size,
					ObjectKey:   objectKey,
					PublicURL:   publicURL,
				})
			}
		}

	case "application/json":
		var payload map[string]any
		if err := decodeJSONBody(r, 8<<20, &payload); err != nil {
			return nil, nil, nil, errors.New("invalid JSON request body")
		}
		for k, v := range payload {
			if v == nil {
				continue
			}
			switch val := v.(type) {
			case string:
				fields[k] = []string{val}
			case []any:
				for _, item := range val {
					if item != nil {
						fields[k] = append(fields[k], fmt.Sprint(item))
					}
				}
			default:
				fields[k] = []string{fmt.Sprint(val)}
			}
		}

	case "", "application/x-www-form-urlencoded":
		if err := r.ParseForm(); err != nil {
			return nil, nil, nil, errors.New("invalid form payload")
		}
		for k, vals := range r.PostForm {
			copied := make([]string, len(vals))
			copy(copied, vals)
			fields[k] = copied
		}

	default:
		return nil, nil, nil, errors.New("unsupported Content-Type")
	}

	return fields, inputFiles, uploads, nil
}

func (a *App) cleanupR2Uploads(ctx context.Context, uploads []models.Upload) {
	for _, u := range uploads {
		if err := a.Storage.Delete(ctx, u.ObjectKey); err != nil && a.Logger != nil {
			a.Logger.Printf("WARN failed to clean up R2 object %q: %v", u.ObjectKey, err)
		}
	}
}

func buildJobView(job *models.Job, positions map[string]int) map[string]any {
	view := make(map[string]any)
	if len(job.StudioView) > 0 {
		_ = json.Unmarshal(job.StudioView, &view)
	}

	view["id"] = job.ID
	view["status"] = job.Status
	view["kind"] = job.Kind
	if job.StudioJobID != "" {
		view["studio_job_id"] = job.StudioJobID
	}
	if _, ok := view["prompt"]; !ok || view["prompt"] == "" {
		view["prompt"] = job.Prompt
	}
	if pos, ok := positions[job.ID]; ok {
		view["queue_position"] = pos
	} else {
		view["queue_position"] = nil
	}
	if job.Stage != "" {
		view["stage"] = job.Stage
	}
	if job.Progress != nil {
		view["progress"] = *job.Progress
	}
	if job.Error != "" {
		view["error"] = job.Error
	} else if _, ok := view["error"]; !ok {
		view["error"] = nil
	}
	if job.CancelRequested && job.Status == protocol.StatusRunning {
		view["cancel_requested"] = true
	}
	view["created_at"] = job.CreatedAt
	view["started_at"] = job.StartedAt
	view["finished_at"] = job.FinishedAt

	populateInputURLs(view, job.InputFiles)
	return view
}

func populateInputURLs(view map[string]any, inputs []protocol.InputFile) {
	var refURLs []string
	var refVideoURLs []string
	for _, f := range inputs {
		switch f.Field {
		case "image":
			view["image_url"] = f.URL
		case "last_image":
			view["last_image_url"] = f.URL
		case "audio":
			view["guide_audio_url"] = f.URL
		case "video", "media":
			view["input_media_url"] = f.URL
		case "ref_image":
			refURLs = append(refURLs, f.URL)
		case "ref_video":
			refVideoURLs = append(refVideoURLs, f.URL)
		}
	}
	if len(refURLs) > 0 {
		view["ref_urls"] = refURLs
	} else if _, ok := view["ref_urls"]; !ok {
		view["ref_urls"] = []string{}
	}
	if len(refVideoURLs) > 0 {
		view["ref_video_urls"] = refVideoURLs
	} else if _, ok := view["ref_video_urls"]; !ok {
		view["ref_video_urls"] = []string{}
	}
}

func firstField(fields map[string][]string, key string) string {
	if vals := fields[key]; len(vals) > 0 {
		return vals[0]
	}
	return ""
}

func extractStringField(raw json.RawMessage, key string) string {
	if len(raw) == 0 {
		return ""
	}
	var m map[string]any
	if err := json.Unmarshal(raw, &m); err != nil {
		return ""
	}
	v, _ := m[key].(string)
	return v
}
