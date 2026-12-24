package config

import (
	"errors"
	"fmt"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/joho/godotenv"
)

const DefaultR2KeyPrefix = "studio-proxy"

// R2Config holds Cloudflare R2 S3-compatible storage settings.
type R2Config struct {
	Endpoint        string
	AccessKeyID     string
	SecretAccessKey string
	Bucket          string
	PublicBaseURL   string
	KeyPrefix       string
}

// Config holds environment-driven configuration for the public proxy server.
type Config struct {
	ListenAddr     string
	APIKey         string
	DBPath         string
	R2             R2Config
	CORSOrigins    []string
	MaxUploadBytes  int64
	LeaseTTL        time.Duration
	WorkerOnline    time.Duration
	JobRetention    time.Duration
	CleanupInterval time.Duration
}

// App is the global loaded configuration singleton.
var App Config

// Load reads configuration from environment variables (loading .env via godotenv if present)
// and updates the global App singleton.
func Load() (Config, error) {
	if envFile := strings.TrimSpace(os.Getenv("PROXY_ENV_FILE")); envFile != "" {
		_ = godotenv.Load(envFile)
	} else {
		_ = godotenv.Load()
	}

	apiKey := strings.TrimSpace(os.Getenv("PROXY_API_KEY"))
	if apiKey == "" {
		return Config{}, errors.New("PROXY_API_KEY environment variable is required")
	}

	dbPath := strings.TrimSpace(os.Getenv("PROXY_DB_PATH"))
	if dbPath == "" {
		dbPath = "./proxy.db"
	}

	keyPrefix := strings.Trim(strings.TrimSpace(os.Getenv("R2_KEY_PREFIX")), "/")
	if keyPrefix == "" {
		keyPrefix = DefaultR2KeyPrefix
	}

	r2Cfg := R2Config{
		Endpoint:        strings.TrimRight(strings.TrimSpace(os.Getenv("R2_ENDPOINT")), "/"),
		AccessKeyID:     strings.TrimSpace(os.Getenv("R2_ACCESS_KEY_ID")),
		SecretAccessKey: strings.TrimSpace(os.Getenv("R2_SECRET_ACCESS_KEY")),
		Bucket:          strings.TrimSpace(os.Getenv("R2_BUCKET")),
		PublicBaseURL:   strings.TrimRight(strings.TrimSpace(os.Getenv("R2_PUBLIC_BASE_URL")), "/"),
		KeyPrefix:       keyPrefix,
	}
	if err := r2Cfg.Validate(); err != nil {
		return Config{}, err
	}

	listenAddr := strings.TrimSpace(os.Getenv("PROXY_LISTEN_ADDR"))
	if listenAddr == "" {
		listenAddr = ":8090"
	}

	corsOrigins := []string{
		"http://localhost:4321",
		"http://localhost:3000",
		"http://localhost:8080",
	}
	if raw := strings.TrimSpace(os.Getenv("CORS_ORIGINS")); raw != "" {
		corsOrigins = nil
		for _, part := range strings.Split(raw, ",") {
			if o := strings.TrimSpace(part); o != "" {
				corsOrigins = append(corsOrigins, o)
			}
		}
	}

	maxUploadMB := int64(512)
	if raw := strings.TrimSpace(os.Getenv("PROXY_MAX_UPLOAD_MB")); raw != "" {
		v, err := strconv.ParseInt(raw, 10, 64)
		if err != nil || v <= 0 {
			return Config{}, fmt.Errorf("invalid PROXY_MAX_UPLOAD_MB %q", raw)
		}
		maxUploadMB = v
	}

	leaseTTL := 120 * time.Second
	if raw := strings.TrimSpace(os.Getenv("PROXY_LEASE_TTL")); raw != "" {
		d, err := time.ParseDuration(raw)
		if err != nil || d <= 0 {
			return Config{}, fmt.Errorf("invalid PROXY_LEASE_TTL %q", raw)
		}
		leaseTTL = d
	}

	workerOnline := 60 * time.Second
	if raw := strings.TrimSpace(os.Getenv("PROXY_WORKER_ONLINE_TTL")); raw != "" {
		d, err := time.ParseDuration(raw)
		if err != nil || d <= 0 {
			return Config{}, fmt.Errorf("invalid PROXY_WORKER_ONLINE_TTL %q", raw)
		}
		workerOnline = d
	}

	jobRetention := 24 * time.Hour
	if raw := strings.TrimSpace(os.Getenv("PROXY_JOB_RETENTION")); raw != "" {
		d, err := time.ParseDuration(raw)
		if err != nil || d < 0 {
			return Config{}, fmt.Errorf("invalid PROXY_JOB_RETENTION %q", raw)
		}
		jobRetention = d
	}

	cleanupInterval := 24 * time.Hour
	if raw := strings.TrimSpace(os.Getenv("PROXY_CLEANUP_INTERVAL")); raw != "" {
		d, err := time.ParseDuration(raw)
		if err != nil || d <= 0 {
			return Config{}, fmt.Errorf("invalid PROXY_CLEANUP_INTERVAL %q", raw)
		}
		cleanupInterval = d
	}

	cfg := Config{
		ListenAddr:      listenAddr,
		APIKey:          apiKey,
		DBPath:          dbPath,
		R2:              r2Cfg,
		CORSOrigins:     corsOrigins,
		MaxUploadBytes:  maxUploadMB * 1024 * 1024,
		LeaseTTL:        leaseTTL,
		WorkerOnline:    workerOnline,
		JobRetention:    jobRetention,
		CleanupInterval: cleanupInterval,
	}
	App = cfg
	return cfg, nil
}

// Validate checks that all required Cloudflare R2 environment variables are set.
func (c R2Config) Validate() error {
	var missing []string
	if c.Endpoint == "" {
		missing = append(missing, "R2_ENDPOINT")
	}
	if c.AccessKeyID == "" {
		missing = append(missing, "R2_ACCESS_KEY_ID")
	}
	if c.SecretAccessKey == "" {
		missing = append(missing, "R2_SECRET_ACCESS_KEY")
	}
	if c.Bucket == "" {
		missing = append(missing, "R2_BUCKET")
	}
	if c.PublicBaseURL == "" {
		missing = append(missing, "R2_PUBLIC_BASE_URL")
	}
	if len(missing) > 0 {
		return fmt.Errorf("missing required Cloudflare R2 environment variables: %s", strings.Join(missing, ", "))
	}
	return nil
}
