package models

import (
	"encoding/json"

	"minimax-h3-proxy/internal/protocol"
)

// Job represents a persisted queue entry in SQLite.
type Job struct {
	ID                string
	Endpoint          string
	SourceJobID       string
	SourceStudioJobID string
	SourceVideoURL    string
	Kind              string
	Prompt            string
	FormFields        map[string][]string
	InputFiles        []protocol.InputFile
	Status            string
	Stage             string
	Progress          *float64
	Error             string
	StudioJobID       string
	StudioView        json.RawMessage
	WorkerID          string
	LeaseExpiresAt    int64
	CancelRequested   bool
	CreatedAt         float64
	StartedAt         *float64
	FinishedAt        *float64
	UpdatedAt         float64
}

// Upload represents an R2 object bound to a job (input or output) or standalone upload.
type Upload struct {
	ID          string
	JobID       string
	Direction   string
	Category    string
	Filename    string
	ContentType string
	Size        int64
	ObjectKey   string
	PublicURL   string
	CreatedAt   float64
}

// ToProtocol converts an Upload into the external API payload.
func (u Upload) ToProtocol() protocol.UploadResponse {
	return protocol.UploadResponse{
		ID:          u.ID,
		JobID:       u.JobID,
		Direction:   u.Direction,
		Category:    u.Category,
		Filename:    u.Filename,
		ContentType: u.ContentType,
		Size:        u.Size,
		ObjectKey:   u.ObjectKey,
		URL:         u.PublicURL,
		APIURL:      "/api/files/" + u.ID,
	}
}

// Worker tracks the latest heartbeat and synced metadata from a CLI worker.
type Worker struct {
	WorkerID      string          `json:"worker_id"`
	StudioURL     string          `json:"studio_url,omitempty"`
	StudioHealth  json.RawMessage `json:"studio_health,omitempty"`
	StudioPresets json.RawMessage `json:"-"`
	LastSeenAt    float64         `json:"last_seen_at"`
}
