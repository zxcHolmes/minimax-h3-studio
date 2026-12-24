package dao

import (
	"context"
	"database/sql"
	"encoding/json"

	"minimax-h3-proxy/internal/protocol"
	"minimax-h3-proxy/server/models"
)

// WorkerDAO persists CLI worker heartbeats and cached Studio metadata.
type WorkerDAO struct {
	db *sql.DB
}

// NewWorkerDAO returns a WorkerDAO backed by db.
func NewWorkerDAO(db *DB) *WorkerDAO {
	return &WorkerDAO{db: db.SQL}
}

// Upsert inserts or updates a worker heartbeat record.
func (d *WorkerDAO) Upsert(ctx context.Context, req protocol.WorkerRegisterRequest) error {
	now := NowFloat()
	_, err := d.db.ExecContext(ctx, `
		INSERT INTO workers (worker_id, studio_url, studio_health_json, studio_presets_json, last_seen_at)
		VALUES (?, ?, ?, ?, ?)
		ON CONFLICT(worker_id) DO UPDATE SET
			studio_url = CASE WHEN excluded.studio_url != '' THEN excluded.studio_url ELSE workers.studio_url END,
			studio_health_json = COALESCE(excluded.studio_health_json, workers.studio_health_json),
			studio_presets_json = COALESCE(excluded.studio_presets_json, workers.studio_presets_json),
			last_seen_at = excluded.last_seen_at`,
		req.WorkerID, req.StudioURL, nullableBytes(req.StudioHealth), nullableBytes(req.StudioPresets), now,
	)
	return err
}

// List returns workers ordered by most recently seen.
func (d *WorkerDAO) List(ctx context.Context) ([]models.Worker, error) {
	rows, err := d.db.QueryContext(ctx, `
		SELECT worker_id, studio_url, studio_health_json, studio_presets_json, last_seen_at
		FROM workers
		ORDER BY last_seen_at DESC`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var workers []models.Worker
	for rows.Next() {
		var w models.Worker
		var health, presets sql.NullString
		if err := rows.Scan(&w.WorkerID, &w.StudioURL, &health, &presets, &w.LastSeenAt); err != nil {
			return nil, err
		}
		if health.Valid && health.String != "" {
			w.StudioHealth = json.RawMessage(health.String)
		}
		if presets.Valid && presets.String != "" {
			w.StudioPresets = json.RawMessage(presets.String)
		}
		workers = append(workers, w)
	}
	return workers, rows.Err()
}
