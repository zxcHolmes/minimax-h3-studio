package handlers

import (
	"errors"
	"net/http"
	"strings"

	"github.com/gorilla/mux"

	"minimax-h3-proxy/internal/protocol"
	"minimax-h3-proxy/server/dao"
)

// RegisterWorker updates worker heartbeat and synced Studio metadata.
func (a *App) RegisterWorker(w http.ResponseWriter, r *http.Request) {
	var req protocol.WorkerRegisterRequest
	if err := decodeJSONBody(r, 8<<20, &req); err != nil {
		RespondWithError(w, "invalid worker registration body")
		return
	}
	req.WorkerID = strings.TrimSpace(req.WorkerID)
	if req.WorkerID == "" {
		RespondWithError(w, "worker_id is required")
		return
	}
	if err := a.Workers.Upsert(r.Context(), req); err != nil {
		a.respondInternalError(w, "failed to register worker", err)
		return
	}
	RespondWithMessage(w, "worker registered")
}

// ClaimJob atomically claims the next queued job (or returns data=null when idle).
func (a *App) ClaimJob(w http.ResponseWriter, r *http.Request) {
	var req protocol.ClaimRequest
	if err := decodeJSONBody(r, 1<<20, &req); err != nil {
		RespondWithError(w, "invalid claim request body")
		return
	}
	req.WorkerID = strings.TrimSpace(req.WorkerID)
	if req.WorkerID == "" {
		RespondWithError(w, "worker_id is required")
		return
	}

	_ = a.Workers.Upsert(r.Context(), protocol.WorkerRegisterRequest{WorkerID: req.WorkerID})

	job, err := a.Jobs.ClaimNext(r.Context(), req.WorkerID, a.Config.LeaseTTL)
	if err != nil {
		a.respondInternalError(w, "failed to claim job", err)
		return
	}
	if job == nil {
		RespondWithJSON(w, nil)
		return
	}

	RespondWithJSON(w, protocol.ClaimedJob{
		ID:                job.ID,
		Endpoint:          job.Endpoint,
		SourceJobID:       job.SourceJobID,
		SourceStudioJobID: job.SourceStudioJobID,
		SourceVideoURL:    job.SourceVideoURL,
		Kind:              job.Kind,
		Prompt:            job.Prompt,
		FormFields:        job.FormFields,
		InputFiles:        job.InputFiles,
		StudioJobID:       job.StudioJobID,
		LeaseExpiresAt:    job.LeaseExpiresAt,
	})
}

// HeartbeatJob extends a running job's lease and reports live progress and cancel state.
func (a *App) HeartbeatJob(w http.ResponseWriter, r *http.Request) {
	id := mux.Vars(r)["id"]
	var req protocol.HeartbeatRequest
	if err := decodeJSONBody(r, 4<<20, &req); err != nil {
		RespondWithError(w, "invalid heartbeat request body")
		return
	}
	cancelRequested, leaseExpires, err := a.Jobs.Heartbeat(r.Context(), id, req, a.Config.LeaseTTL)
	if errors.Is(err, dao.ErrNotFound) {
		RespondWithError(w, "job not found")
		return
	}
	if errors.Is(err, dao.ErrConflict) {
		RespondWithError(w, "job is leased to a different worker")
		return
	}
	if err != nil {
		a.respondInternalError(w, "failed to update heartbeat", err)
		return
	}
	if strings.TrimSpace(req.WorkerID) != "" {
		_ = a.Workers.Upsert(r.Context(), protocol.WorkerRegisterRequest{WorkerID: strings.TrimSpace(req.WorkerID)})
	}
	RespondWithJSON(w, protocol.HeartbeatResponse{
		OK:              true,
		CancelRequested: cancelRequested,
		LeaseExpiresAt:  leaseExpires,
	})
}

// CompleteJob finalizes a job with status done, failed, or canceled.
func (a *App) CompleteJob(w http.ResponseWriter, r *http.Request) {
	id := mux.Vars(r)["id"]
	var req protocol.CompleteRequest
	if err := decodeJSONBody(r, 8<<20, &req); err != nil {
		RespondWithError(w, "invalid completion request body")
		return
	}
	err := a.Jobs.Complete(r.Context(), id, req)
	if errors.Is(err, dao.ErrNotFound) {
		RespondWithError(w, "job not found")
		return
	}
	if err != nil {
		RespondWithError(w, "failed to complete job")
		return
	}
	RespondWithMessage(w, "job completed")
}
