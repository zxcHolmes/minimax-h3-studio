package main

import (
	"context"
	"errors"
	"log"
	"os"
	"os/signal"
	"syscall"
)

func main() {
	logger := log.New(os.Stdout, "[proxy-cli] ", log.LstdFlags)

	cfg, err := LoadConfig(os.Args[1:])
	if err != nil {
		logger.Fatalf("configuration error: %v", err)
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	logger.Printf("starting worker %q (server=%s, studio=%s, poll=%s)", cfg.WorkerID, cfg.ServerURL, cfg.StudioURL, cfg.PollInterval)

	worker := NewWorker(cfg, logger)
	if err := worker.Run(ctx); err != nil && !errors.Is(err, context.Canceled) {
		logger.Fatalf("worker stopped with error: %v", err)
	}
	logger.Printf("worker stopped cleanly")
}
