package main

import (
	"context"
	"encoding/json"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"sync"
	"testing"
	"time"

	"minimax-h3-proxy/internal/protocol"
)

func TestWorkerEndToEndWithMockStudioAndProxy(t *testing.T) {
	const apiKey = "worker-test-key"

	var (
		mu                sync.Mutex
		studioReceivedImg []byte
		studioPollCount   int
		uploadedFiles     = map[string][]byte{}
		completedReq      *protocol.CompleteRequest
	)

	writeOK := func(w http.ResponseWriter, data any) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		_ = json.NewEncoder(w).Encode(map[string]any{"success": true, "data": data})
	}

	// Mock MiniMax-H3 Studio server using standard {success, data} responses
	studioSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.Method == http.MethodGet && r.URL.Path == "/api/health":
			writeOK(w, map[string]any{"state": "ready"})

		case r.Method == http.MethodGet && r.URL.Path == "/api/presets":
			writeOK(w, map[string]any{"resolutions": []any{}})

		case r.Method == http.MethodPost && r.URL.Path == "/api/jobs":
			if err := r.ParseMultipartForm(16 << 20); err != nil {
				http.Error(w, err.Error(), http.StatusBadRequest)
				return
			}
			f, _, err := r.FormFile("image")
			if err != nil {
				http.Error(w, "missing image", http.StatusBadRequest)
				return
			}
			imgBytes, _ := io.ReadAll(f)
			_ = f.Close()
			mu.Lock()
			studioReceivedImg = imgBytes
			mu.Unlock()

			writeOK(w, map[string]any{"id": "st-job-1", "status": "queued", "stage": "queued", "progress": 0})

		case r.Method == http.MethodGet && r.URL.Path == "/api/jobs/st-job-1":
			mu.Lock()
			studioPollCount++
			n := studioPollCount
			mu.Unlock()
			if n == 1 {
				writeOK(w, map[string]any{"id": "st-job-1", "status": "running", "stage": "sampling", "progress": 0.5})
				return
			}
			writeOK(w, map[string]any{
				"id":          "st-job-1",
				"status":      "done",
				"stage":       "done",
				"progress":    1.0,
				"picture_url": "/files/pictures/st-job-1.png",
				"thumb_url":   "/files/thumbs/st-job-1.jpg",
				"image_url":   "/files/uploads/local-input.png",
			})

		case r.Method == http.MethodGet && r.URL.Path == "/files/pictures/st-job-1.png":
			w.Header().Set("Content-Type", "image/png")
			_, _ = w.Write([]byte("generated-png-bytes"))

		case r.Method == http.MethodGet && r.URL.Path == "/files/thumbs/st-job-1.jpg":
			w.Header().Set("Content-Type", "image/jpeg")
			_, _ = w.Write([]byte("generated-thumb-bytes"))

		default:
			http.NotFound(w, r)
		}
	}))
	defer studioSrv.Close()

	// Mock public proxy server using standard {success, data} responses
	claimedOnce := false
	proxySrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-API-Key") != apiKey {
			http.Error(w, `{"success":false,"message":"unauthorized"}`, http.StatusUnauthorized)
			return
		}
		switch {
		case r.Method == http.MethodPost && r.URL.Path == "/api/worker/register":
			writeOK(w, nil)

		case r.Method == http.MethodPost && r.URL.Path == "/api/worker/claim":
			mu.Lock()
			already := claimedOnce
			claimedOnce = true
			mu.Unlock()
			if already {
				writeOK(w, nil)
				return
			}
			writeOK(w, protocol.ClaimedJob{
				ID:       "proxy-job-1",
				Endpoint: "/api/jobs",
				Kind:     "image",
				Prompt:   "test edit",
				FormFields: map[string][]string{
					"kind":        {"image"},
					"image_model": {"flux-klein-4b"},
					"prompt":      {"test edit"},
				},
				InputFiles: []protocol.InputFile{{
					ID:          "in-file-1",
					Field:       "image",
					Filename:    "input.png",
					ContentType: "image/png",
					URL:         "https://cdn.example.com/studio-proxy/jobs/proxy-job-1/inputs/input.png",
					APIURL:      "/api/files/in-file-1",
				}},
			})

		case r.Method == http.MethodGet && r.URL.Path == "/api/files/in-file-1":
			w.Header().Set("Content-Type", "image/png")
			_, _ = w.Write([]byte("input-image-from-r2"))

		case r.Method == http.MethodPost && r.URL.Path == "/api/worker/jobs/proxy-job-1/heartbeat":
			writeOK(w, protocol.HeartbeatResponse{OK: true, CancelRequested: false})

		case r.Method == http.MethodPost && r.URL.Path == "/api/upload":
			if err := r.ParseMultipartForm(16 << 20); err != nil {
				http.Error(w, err.Error(), http.StatusBadRequest)
				return
			}
			if r.FormValue("job_id") != "proxy-job-1" {
				http.Error(w, "missing job_id binding", http.StatusBadRequest)
				return
			}
			f, hdr, err := r.FormFile("file")
			if err != nil {
				http.Error(w, err.Error(), http.StatusBadRequest)
				return
			}
			data, _ := io.ReadAll(f)
			_ = f.Close()
			mu.Lock()
			uploadedFiles[hdr.Filename] = data
			mu.Unlock()

			writeOK(w, protocol.UploadResponse{
				ID:        "out-" + hdr.Filename,
				JobID:     "proxy-job-1",
				Direction: protocol.DirectionOutput,
				Category:  r.FormValue("category"),
				Filename:  hdr.Filename,
				Size:      int64(len(data)),
				URL:       "https://cdn.example.com/studio-proxy/jobs/proxy-job-1/outputs/" + hdr.Filename,
				APIURL:    "/api/files/out-" + hdr.Filename,
			})

		case r.Method == http.MethodPost && r.URL.Path == "/api/worker/jobs/proxy-job-1/complete":
			var req protocol.CompleteRequest
			_ = json.NewDecoder(r.Body).Decode(&req)
			mu.Lock()
			completedReq = &req
			mu.Unlock()
			writeOK(w, nil)

		default:
			http.NotFound(w, r)
		}
	}))
	defer proxySrv.Close()

	cfg := Config{
		StudioURL:          studioSrv.URL,
		ServerURL:          proxySrv.URL,
		APIKey:             apiKey,
		WorkerID:           "test-worker",
		PollInterval:       20 * time.Millisecond,
		StudioPollInterval: 20 * time.Millisecond,
		HeartbeatInterval:  50 * time.Millisecond,
	}

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	w := NewWorker(cfg, log.New(io.Discard, "", 0))
	go func() { _ = w.Run(ctx) }()

	deadline := time.Now().Add(3 * time.Second)
	for time.Now().Before(deadline) {
		mu.Lock()
		done := completedReq != nil
		mu.Unlock()
		if done {
			break
		}
		time.Sleep(25 * time.Millisecond)
	}
	cancel()

	mu.Lock()
	defer mu.Unlock()
	if string(studioReceivedImg) != "input-image-from-r2" {
		t.Fatalf("Studio did not receive forwarded input file: got %q", string(studioReceivedImg))
	}
	if completedReq == nil {
		t.Fatalf("worker did not complete job in time")
	}
	if completedReq.Status != protocol.StatusDone {
		t.Fatalf("expected status done, got %q (err=%q)", completedReq.Status, completedReq.Error)
	}
	if string(uploadedFiles["st-job-1.png"]) != "generated-png-bytes" {
		t.Fatalf("missing uploaded picture artifact")
	}
	if string(uploadedFiles["st-job-1.jpg"]) != "generated-thumb-bytes" {
		t.Fatalf("missing uploaded thumb artifact")
	}

	var view map[string]any
	if err := json.Unmarshal(completedReq.StudioView, &view); err != nil {
		t.Fatalf("unmarshal studio_view: %v", err)
	}
	if view["picture_url"] != "https://cdn.example.com/studio-proxy/jobs/proxy-job-1/outputs/st-job-1.png" {
		t.Fatalf("picture_url not rewritten to R2 URL: %v", view["picture_url"])
	}
	if _, exists := view["image_url"]; exists {
		t.Fatalf("Studio-local image_url should have been stripped from StudioView")
	}
}
