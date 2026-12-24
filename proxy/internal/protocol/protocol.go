package protocol

import "encoding/json"

const (
	StatusQueued   = "queued"
	StatusRunning  = "running"
	StatusDone     = "done"
	StatusFailed   = "failed"
	StatusCanceled = "canceled"

	DirectionInput   = "input"
	DirectionOutput  = "output"
	DirectionGeneral = "general"
)

// InputFile describes a file submitted with a job, stored in R2, and fetchable by the CLI via APIURL.
type InputFile struct {
	ID          string `json:"id"`
	Field       string `json:"field"`
	Filename    string `json:"filename"`
	ContentType string `json:"content_type"`
	Size        int64  `json:"size"`
	ObjectKey   string `json:"object_key"`
	URL         string `json:"url"`
	APIURL      string `json:"api_url"`
}

// UploadResponse is returned by POST /api/upload and GET /api/jobs/{id}/files.
type UploadResponse struct {
	ID          string `json:"id"`
	JobID       string `json:"job_id,omitempty"`
	Direction   string `json:"direction"`
	Category    string `json:"category"`
	Filename    string `json:"filename"`
	ContentType string `json:"content_type"`
	Size        int64  `json:"size"`
	ObjectKey   string `json:"object_key"`
	URL         string `json:"url"`
	APIURL      string `json:"api_url"`
}

// WorkerRegisterRequest is sent periodically by the CLI worker to report Studio status.
type WorkerRegisterRequest struct {
	WorkerID      string          `json:"worker_id"`
	StudioURL     string          `json:"studio_url,omitempty"`
	StudioHealth  json.RawMessage `json:"studio_health,omitempty"`
	StudioPresets json.RawMessage `json:"studio_presets,omitempty"`
}

// ClaimRequest is sent by a CLI worker to poll and claim the next queued job.
type ClaimRequest struct {
	WorkerID string `json:"worker_id"`
}

// ClaimedJob contains everything a CLI worker needs to execute a job on MiniMax-H3 Studio.
type ClaimedJob struct {
	ID                string              `json:"id"`
	Endpoint          string              `json:"endpoint"`
	SourceJobID       string              `json:"source_job_id,omitempty"`
	SourceStudioJobID string              `json:"source_studio_job_id,omitempty"`
	SourceVideoURL    string              `json:"source_video_url,omitempty"`
	Kind              string              `json:"kind"`
	Prompt            string              `json:"prompt"`
	FormFields        map[string][]string `json:"form_fields"`
	InputFiles        []InputFile         `json:"input_files"`
	StudioJobID       string              `json:"studio_job_id,omitempty"`
	LeaseExpiresAt    int64               `json:"lease_expires_at"`
}

// HeartbeatRequest renews a job's lease and reports live execution progress.
type HeartbeatRequest struct {
	WorkerID    string          `json:"worker_id"`
	StudioJobID string          `json:"studio_job_id,omitempty"`
	Stage       string          `json:"stage,omitempty"`
	Progress    *float64        `json:"progress,omitempty"`
	StudioView  json.RawMessage `json:"studio_view,omitempty"`
}

// HeartbeatResponse tells the worker whether cancellation was requested and when the lease expires.
type HeartbeatResponse struct {
	OK              bool  `json:"ok"`
	CancelRequested bool  `json:"cancel_requested"`
	LeaseExpiresAt  int64 `json:"lease_expires_at"`
}

// CompleteRequest finalizes a job with status done, failed, or canceled.
type CompleteRequest struct {
	WorkerID    string          `json:"worker_id"`
	Status      string          `json:"status"`
	Error       string          `json:"error,omitempty"`
	StudioJobID string          `json:"studio_job_id,omitempty"`
	Stage       string          `json:"stage,omitempty"`
	Progress    *float64        `json:"progress,omitempty"`
	StudioView  json.RawMessage `json:"studio_view,omitempty"`
}
