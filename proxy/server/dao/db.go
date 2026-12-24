package dao

import (
	"crypto/rand"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"time"

	_ "modernc.org/sqlite"
)

var (
	ErrNotFound = errors.New("not found")
	ErrConflict = errors.New("conflict")
)

// DB wraps the SQLite handle shared across entity DAOs.
type DB struct {
	SQL *sql.DB
}

// Open opens or creates the SQLite database at dbPath and applies schema migrations.
func Open(dbPath string) (*DB, error) {
	if dir := filepath.Dir(dbPath); dir != "" && dir != "." {
		if err := os.MkdirAll(dir, 0o755); err != nil {
			return nil, err
		}
	}

	dsn := fmt.Sprintf("file:%s?_pragma=busy_timeout(5000)&_pragma=journal_mode(WAL)&_pragma=foreign_keys(ON)&_pragma=synchronous(NORMAL)", dbPath)
	sqlDB, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, err
	}
	// SQLite permits a single writer; one connection serializes transactions cleanly without SQLITE_BUSY.
	sqlDB.SetMaxOpenConns(1)
	sqlDB.SetMaxIdleConns(1)

	if err := sqlDB.Ping(); err != nil {
		_ = sqlDB.Close()
		return nil, err
	}

	d := &DB{SQL: sqlDB}
	if err := d.migrate(); err != nil {
		_ = sqlDB.Close()
		return nil, err
	}
	return d, nil
}

// Close closes the underlying SQLite connection.
func (d *DB) Close() error {
	return d.SQL.Close()
}

func (d *DB) migrate() error {
	schema := `
	CREATE TABLE IF NOT EXISTS jobs (
		id TEXT PRIMARY KEY,
		endpoint TEXT NOT NULL,
		source_job_id TEXT NOT NULL DEFAULT '',
		source_studio_job_id TEXT NOT NULL DEFAULT '',
		source_video_url TEXT NOT NULL DEFAULT '',
		kind TEXT NOT NULL DEFAULT 'video',
		prompt TEXT NOT NULL DEFAULT '',
		form_fields_json TEXT NOT NULL DEFAULT '{}',
		input_files_json TEXT NOT NULL DEFAULT '[]',
		status TEXT NOT NULL,
		stage TEXT NOT NULL DEFAULT '',
		progress REAL,
		error TEXT NOT NULL DEFAULT '',
		studio_job_id TEXT NOT NULL DEFAULT '',
		studio_view_json TEXT,
		worker_id TEXT NOT NULL DEFAULT '',
		lease_expires_at INTEGER NOT NULL DEFAULT 0,
		cancel_requested INTEGER NOT NULL DEFAULT 0,
		created_at REAL NOT NULL,
		started_at REAL,
		finished_at REAL,
		updated_at REAL NOT NULL
	);
	CREATE INDEX IF NOT EXISTS idx_jobs_status_created ON jobs(status, created_at ASC);
	CREATE INDEX IF NOT EXISTS idx_jobs_created_desc ON jobs(created_at DESC, id DESC);

	CREATE TABLE IF NOT EXISTS uploads (
		id TEXT PRIMARY KEY,
		job_id TEXT NOT NULL DEFAULT '',
		direction TEXT NOT NULL,
		category TEXT NOT NULL,
		filename TEXT NOT NULL,
		content_type TEXT NOT NULL,
		size INTEGER NOT NULL,
		object_key TEXT NOT NULL UNIQUE,
		public_url TEXT NOT NULL,
		created_at REAL NOT NULL
	);
	CREATE INDEX IF NOT EXISTS idx_uploads_job_id ON uploads(job_id);

	CREATE TABLE IF NOT EXISTS workers (
		worker_id TEXT PRIMARY KEY,
		studio_url TEXT NOT NULL DEFAULT '',
		studio_health_json TEXT,
		studio_presets_json TEXT,
		last_seen_at REAL NOT NULL
	);
	`
	_, err := d.SQL.Exec(schema)
	return err
}

// NowFloat returns the current UNIX timestamp in fractional seconds.
func NowFloat() float64 {
	return float64(time.Now().UnixNano()) / 1e9
}

func newRandomID(numBytes int) string {
	b := make([]byte, numBytes)
	if _, err := rand.Read(b); err != nil {
		panic(fmt.Sprintf("crypto/rand failed: %v", err))
	}
	return hex.EncodeToString(b)
}

func nullableBytes(b json.RawMessage) any {
	if len(b) == 0 {
		return nil
	}
	return string(b)
}

func boolToInt(v bool) int {
	if v {
		return 1
	}
	return 0
}
