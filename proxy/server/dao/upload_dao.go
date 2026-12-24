package dao

import (
	"context"
	"database/sql"
	"errors"

	"minimax-h3-proxy/server/models"
)

// UploadDAO manages R2 file binding records in SQLite.
type UploadDAO struct {
	db *sql.DB
}

// NewUploadDAO returns an UploadDAO backed by db.
func NewUploadDAO(db *DB) *UploadDAO {
	return &UploadDAO{db: db.SQL}
}

// Create inserts a file binding record.
func (d *UploadDAO) Create(ctx context.Context, u *models.Upload) error {
	if u.ID == "" {
		u.ID = newRandomID(8)
	}
	if u.CreatedAt == 0 {
		u.CreatedAt = NowFloat()
	}
	_, err := d.db.ExecContext(ctx, `
		INSERT INTO uploads (id, job_id, direction, category, filename, content_type, size, object_key, public_url, created_at)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
		u.ID, u.JobID, u.Direction, u.Category, u.Filename, u.ContentType, u.Size, u.ObjectKey, u.PublicURL, u.CreatedAt,
	)
	return err
}

// Get fetches an upload record by ID.
func (d *UploadDAO) Get(ctx context.Context, id string) (*models.Upload, error) {
	var u models.Upload
	err := d.db.QueryRowContext(ctx, `
		SELECT id, job_id, direction, category, filename, content_type, size, object_key, public_url, created_at
		FROM uploads WHERE id = ?`, id,
	).Scan(&u.ID, &u.JobID, &u.Direction, &u.Category, &u.Filename, &u.ContentType, &u.Size, &u.ObjectKey, &u.PublicURL, &u.CreatedAt)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, ErrNotFound
	}
	if err != nil {
		return nil, err
	}
	return &u, nil
}

// ListByJob returns all uploads (both input and output) bound to a job.
func (d *UploadDAO) ListByJob(ctx context.Context, jobID string) ([]models.Upload, error) {
	rows, err := d.db.QueryContext(ctx, `
		SELECT id, job_id, direction, category, filename, content_type, size, object_key, public_url, created_at
		FROM uploads
		WHERE job_id = ?
		ORDER BY created_at ASC, id ASC`, jobID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var out []models.Upload
	for rows.Next() {
		var u models.Upload
		if err := rows.Scan(&u.ID, &u.JobID, &u.Direction, &u.Category, &u.Filename, &u.ContentType, &u.Size, &u.ObjectKey, &u.PublicURL, &u.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, u)
	}
	return out, rows.Err()
}
