package main

import (
	"errors"
	"flag"
	"fmt"
	"net/url"
	"os"
	"strings"
	"time"

	"github.com/joho/godotenv"
)

// Config holds CLI worker settings loaded from flags and environment variables.
type Config struct {
	StudioURL          string
	StudioPassword     string
	ServerURL          string
	APIKey             string
	WorkerID           string
	PollInterval       time.Duration
	StudioPollInterval time.Duration
	HeartbeatInterval  time.Duration
}

// LoadConfig parses CLI flags with environment variable defaults (and optional .env fallback).
func LoadConfig(args []string) (Config, error) {
	loadDotEnv(".env")
	fs := flag.NewFlagSet("minimax-h3-proxy-cli", flag.ContinueOnError)

	defaultWorkerID := strings.TrimSpace(os.Getenv("PROXY_WORKER_ID"))
	if defaultWorkerID == "" {
		host, err := os.Hostname()
		if err != nil || host == "" {
			host = "worker"
		}
		defaultWorkerID = fmt.Sprintf("%s-%d", host, os.Getpid())
	}

	defaultPoll, err := envDuration("PROXY_POLL_INTERVAL", 2*time.Second)
	if err != nil {
		return Config{}, err
	}
	defaultStudioPoll, err := envDuration("STUDIO_POLL_INTERVAL", 2*time.Second)
	if err != nil {
		return Config{}, err
	}
	defaultHeartbeat, err := envDuration("PROXY_HEARTBEAT_INTERVAL", 15*time.Second)
	if err != nil {
		return Config{}, err
	}

	var cfg Config
	fs.StringVar(&cfg.StudioURL, "studio-url", strings.TrimSpace(os.Getenv("STUDIO_URL")), "MiniMax-H3 Studio base URL (env: STUDIO_URL)")
	fs.StringVar(&cfg.StudioPassword, "studio-password", strings.TrimSpace(os.Getenv("STUDIO_PASSWORD")), "Optional MiniMax-H3 Studio password/token (env: STUDIO_PASSWORD)")
	fs.StringVar(&cfg.ServerURL, "server-url", strings.TrimSpace(os.Getenv("PROXY_SERVER_URL")), "Public proxy server base URL (env: PROXY_SERVER_URL)")
	fs.StringVar(&cfg.APIKey, "api-key", strings.TrimSpace(os.Getenv("PROXY_API_KEY")), "Proxy server API key (env: PROXY_API_KEY)")
	fs.StringVar(&cfg.WorkerID, "worker-id", defaultWorkerID, "Unique worker identifier (env: PROXY_WORKER_ID)")
	fs.DurationVar(&cfg.PollInterval, "poll-interval", defaultPoll, "Interval between queue polls when idle (env: PROXY_POLL_INTERVAL)")
	fs.DurationVar(&cfg.StudioPollInterval, "studio-poll-interval", defaultStudioPoll, "Interval between Studio job status polls (env: STUDIO_POLL_INTERVAL)")
	fs.DurationVar(&cfg.HeartbeatInterval, "heartbeat-interval", defaultHeartbeat, "Lease heartbeat interval while running a job (env: PROXY_HEARTBEAT_INTERVAL)")

	if err := fs.Parse(args); err != nil {
		return Config{}, err
	}

	cfg.StudioURL = strings.TrimRight(strings.TrimSpace(cfg.StudioURL), "/")
	cfg.ServerURL = strings.TrimRight(strings.TrimSpace(cfg.ServerURL), "/")
	cfg.APIKey = strings.TrimSpace(cfg.APIKey)
	cfg.WorkerID = strings.TrimSpace(cfg.WorkerID)

	if cfg.StudioURL == "" {
		return Config{}, errors.New("--studio-url (or STUDIO_URL) is required")
	}
	if _, err := url.ParseRequestURI(cfg.StudioURL); err != nil {
		return Config{}, fmt.Errorf("invalid studio URL %q: %w", cfg.StudioURL, err)
	}
	if cfg.ServerURL == "" {
		return Config{}, errors.New("--server-url (or PROXY_SERVER_URL) is required")
	}
	if _, err := url.ParseRequestURI(cfg.ServerURL); err != nil {
		return Config{}, fmt.Errorf("invalid server URL %q: %w", cfg.ServerURL, err)
	}
	if cfg.APIKey == "" {
		return Config{}, errors.New("--api-key (or PROXY_API_KEY) is required")
	}
	if cfg.PollInterval <= 0 || cfg.StudioPollInterval <= 0 || cfg.HeartbeatInterval <= 0 {
		return Config{}, errors.New("poll and heartbeat intervals must be positive")
	}

	return cfg, nil
}

func envDuration(name string, fallback time.Duration) (time.Duration, error) {
	raw := strings.TrimSpace(os.Getenv(name))
	if raw == "" {
		return fallback, nil
	}
	d, err := time.ParseDuration(raw)
	if err != nil {
		return 0, fmt.Errorf("invalid %s %q: %w", name, raw, err)
	}
	return d, nil
}

func loadDotEnv(path string) {
	if custom := strings.TrimSpace(os.Getenv("PROXY_ENV_FILE")); custom != "" {
		path = custom
	}
	_ = godotenv.Load(path)
}
