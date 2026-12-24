package handlers

import (
	"encoding/json"
	"net/http"

	"minimax-h3-proxy/server/dao"
)

// HealthLiveness responds with plain 200 OK for load balancers and container probes.
func (a *App) HealthLiveness(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte("OK"))
}

// GetHealth reports proxy queue counts, online workers, and synced Studio health.
func (a *App) GetHealth(w http.ResponseWriter, r *http.Request) {
	ctx := r.Context()
	queued, running, err := a.Jobs.QueueCounts(ctx)
	if err != nil {
		a.respondInternalError(w, "failed to load queue status", err)
		return
	}
	workers, err := a.Workers.List(ctx)
	if err != nil {
		a.respondInternalError(w, "failed to load worker status", err)
		return
	}

	cutoff := dao.NowFloat() - a.Config.WorkerOnline.Seconds()
	onlineCount := 0
	var latestStudioHealth json.RawMessage
	workerViews := make([]map[string]any, 0, len(workers))
	for _, wk := range workers {
		online := wk.LastSeenAt >= cutoff
		if online {
			onlineCount++
			if len(latestStudioHealth) == 0 && len(wk.StudioHealth) > 0 {
				latestStudioHealth = wk.StudioHealth
			}
		}
		workerViews = append(workerViews, map[string]any{
			"worker_id":    wk.WorkerID,
			"online":       online,
			"last_seen_at": wk.LastSeenAt,
		})
	}

	state := "waiting_for_worker"
	if onlineCount > 0 {
		state = "ready"
	}

	resp := map[string]any{
		"state":          state,
		"queued":         queued,
		"running":        running,
		"online_workers": onlineCount,
		"workers":        workerViews,
	}
	if len(latestStudioHealth) > 0 {
		resp["studio"] = latestStudioHealth
	}
	RespondWithJSON(w, resp)
}

// GetPresets returns the latest Studio presets synced by a CLI worker.
func (a *App) GetPresets(w http.ResponseWriter, r *http.Request) {
	workers, err := a.Workers.List(r.Context())
	if err != nil {
		a.respondInternalError(w, "failed to load presets", err)
		return
	}
	for _, wk := range workers {
		if len(wk.StudioPresets) > 0 {
			RespondWithJSON(w, wk.StudioPresets)
			return
		}
	}
	RespondWithError(w, "no worker has synced Studio presets yet")
}
