package main

import (
	"context"
	"errors"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	gorillaHandlers "github.com/gorilla/handlers"
	"github.com/gorilla/mux"

	"minimax-h3-proxy/server/config"
	"minimax-h3-proxy/server/dao"
	apphandlers "minimax-h3-proxy/server/handlers"
	"minimax-h3-proxy/server/middleware"
	"minimax-h3-proxy/server/storage"
)

func buildHandler(app *apphandlers.App, enableAccessLog bool) http.Handler {
	r := mux.NewRouter()

	// Unauthenticated liveness probes
	r.HandleFunc("/health", app.HealthLiveness).Methods(http.MethodGet)
	r.HandleFunc("/healthz", app.HealthLiveness).Methods(http.MethodGet)

	// Authenticated API subrouter
	api := r.PathPrefix("/api").Subrouter()
	api.Use(middleware.Auth(app.Config.APIKey))

	// System endpoints
	api.HandleFunc("/health", app.GetHealth).Methods(http.MethodGet)
	api.HandleFunc("/presets", app.GetPresets).Methods(http.MethodGet)

	// Job queue endpoints
	api.HandleFunc("/jobs", app.CreateJob).Methods(http.MethodPost)
	api.HandleFunc("/jobs", app.ListJobs).Methods(http.MethodGet)
	api.HandleFunc("/jobs/{id}", app.GetJob).Methods(http.MethodGet)
	api.HandleFunc("/jobs/{id}/files", app.ListJobFiles).Methods(http.MethodGet)
	api.HandleFunc("/jobs/{id}/cancel", app.CancelJob).Methods(http.MethodPost)
	api.HandleFunc("/jobs/{id}/upscale", app.UpscaleJob).Methods(http.MethodPost)
	api.HandleFunc("/jobs/{id}", app.DeleteJob).Methods(http.MethodDelete)
	api.HandleFunc("/upscale", app.UpscaleUpload).Methods(http.MethodPost)

	// R2 upload & file download endpoints
	api.HandleFunc("/upload", app.Upload).Methods(http.MethodPost)
	api.HandleFunc("/files/{id}", app.DownloadFile).Methods(http.MethodGet)

	// CLI worker endpoints
	api.HandleFunc("/worker/register", app.RegisterWorker).Methods(http.MethodPost)
	api.HandleFunc("/worker/claim", app.ClaimJob).Methods(http.MethodPost)
	api.HandleFunc("/worker/jobs/{id}/heartbeat", app.HeartbeatJob).Methods(http.MethodPost)
	api.HandleFunc("/worker/jobs/{id}/complete", app.CompleteJob).Methods(http.MethodPost)

	// Return standard error envelope for unknown routes
	r.NotFoundHandler = http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		apphandlers.RespondWithError(w, "not found")
	})

	corsMiddleware := gorillaHandlers.CORS(
		gorillaHandlers.AllowedOrigins(app.Config.CORSOrigins),
		gorillaHandlers.AllowedMethods([]string{
			http.MethodGet,
			http.MethodPost,
			http.MethodPut,
			http.MethodDelete,
			http.MethodOptions,
		}),
		gorillaHandlers.AllowedHeaders([]string{
			"Authorization",
			"Content-Type",
			"X-API-Key",
		}),
	)

	var handler http.Handler = corsMiddleware(r)
	if enableAccessLog {
		handler = gorillaHandlers.LoggingHandler(os.Stdout, handler)
	}
	return handler
}

func main() {
	logger := log.New(os.Stdout, "[proxy-server] ", log.LstdFlags)

	cfg, err := config.Load()
	if err != nil {
		logger.Fatalf("configuration error: %v", err)
	}

	db, err := dao.Open(cfg.DBPath)
	if err != nil {
		logger.Fatalf("failed to open sqlite database %q: %v", cfg.DBPath, err)
	}
	defer func() {
		if err := db.Close(); err != nil {
			logger.Printf("WARN failed to close sqlite database: %v", err)
		}
	}()

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	r2Store, err := storage.NewR2(ctx, cfg.R2)
	if err != nil {
		logger.Fatalf("failed to initialize Cloudflare R2 storage: %v", err)
	}

	app := &apphandlers.App{
		Config:  cfg,
		Jobs:    dao.NewJobDAO(db),
		Uploads: dao.NewUploadDAO(db),
		Workers: dao.NewWorkerDAO(db),
		Storage: r2Store,
		Logger:  logger,
	}

	cleanupDone := startCleanupLoop(ctx, app, cfg.JobRetention, cfg.CleanupInterval)

	httpServer := &http.Server{
		Addr:              cfg.ListenAddr,
		Handler:           buildHandler(app, true),
		ReadHeaderTimeout: 30 * time.Second,
	}

	go func() {
		<-ctx.Done()
		logger.Printf("INFO shutting down HTTP server...")
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cancel()
		if err := httpServer.Shutdown(shutdownCtx); err != nil {
			logger.Printf("ERROR shutdown failed: %v", err)
		}
	}()

	logger.Printf(
		"INFO listening on %s (db=%s, r2_bucket=%s, r2_prefix=%s, lease=%s, retention=%s, cleanup_interval=%s)",
		cfg.ListenAddr, cfg.DBPath, cfg.R2.Bucket, cfg.R2.KeyPrefix, cfg.LeaseTTL, cfg.JobRetention, cfg.CleanupInterval,
	)
	if err := httpServer.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		stop()
		<-cleanupDone
		logger.Fatalf("server failed: %v", err)
	}
	<-cleanupDone
}
