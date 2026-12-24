package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"log"
	"mime/multipart"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"minimax-h3-proxy/internal/protocol"
	"minimax-h3-proxy/server/config"
	"minimax-h3-proxy/server/dao"
	apphandlers "minimax-h3-proxy/server/handlers"
	"minimax-h3-proxy/server/models"
	"minimax-h3-proxy/server/storage"
)

type apiEnvelope struct {
	Success bool            `json:"success"`
	Data    json.RawMessage `json:"data"`
	Message string          `json:"message"`
}

// mockR2Server implements minimal path-style S3 PutObject/GetObject/DeleteObject for testing R2Storage.
type mockR2Server struct {
	mu      sync.Mutex
	objects map[string]mockR2Object
	srv     *httptest.Server
}

type mockR2Object struct {
	data        []byte
	contentType string
}

func newMockR2Server(t *testing.T) *mockR2Server {
	t.Helper()
	m := &mockR2Server{
		objects: make(map[string]mockR2Object),
	}
	m.srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		key := strings.TrimPrefix(r.URL.Path, "/")
		switch r.Method {
		case http.MethodPut:
			body, err := io.ReadAll(r.Body)
			if err != nil {
				http.Error(w, err.Error(), http.StatusInternalServerError)
				return
			}
			m.mu.Lock()
			m.objects[key] = mockR2Object{
				data:        body,
				contentType: r.Header.Get("Content-Type"),
			}
			m.mu.Unlock()
			w.Header().Set("ETag", `"mock-etag"`)
			w.WriteHeader(http.StatusOK)

		case http.MethodGet:
			m.mu.Lock()
			obj, ok := m.objects[key]
			m.mu.Unlock()
			if !ok {
				w.Header().Set("Content-Type", "application/xml")
				w.WriteHeader(http.StatusNotFound)
				_, _ = w.Write([]byte(`<Error><Code>NoSuchKey</Code><Message>Not found</Message></Error>`))
				return
			}
			if obj.contentType != "" {
				w.Header().Set("Content-Type", obj.contentType)
			}
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write(obj.data)

		case http.MethodDelete:
			m.mu.Lock()
			delete(m.objects, key)
			m.mu.Unlock()
			w.WriteHeader(http.StatusNoContent)

		default:
			http.Error(w, "unsupported method", http.StatusMethodNotAllowed)
		}
	}))
	t.Cleanup(m.srv.Close)
	return m
}

func (m *mockR2Server) count() int {
	m.mu.Lock()
	defer m.mu.Unlock()
	return len(m.objects)
}

func setupTestServer(t *testing.T, leaseTTL time.Duration) (*httptest.Server, *mockR2Server, string) {
	t.Helper()
	r2Mock := newMockR2Server(t)
	dbPath := filepath.Join(t.TempDir(), "proxy.db")
	db, err := dao.Open(dbPath)
	if err != nil {
		t.Fatalf("dao.Open: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })

	const apiKey = "super-secret-test-key"
	cfg := config.Config{
		ListenAddr: ":0",
		APIKey:     apiKey,
		DBPath:     dbPath,
		R2: config.R2Config{
			Endpoint:        r2Mock.srv.URL,
			AccessKeyID:     "test-access-key",
			SecretAccessKey: "test-secret-key",
			Bucket:          "test-bucket",
			PublicBaseURL:   "https://cdn.example.com",
			KeyPrefix:       config.DefaultR2KeyPrefix,
		},
		CORSOrigins:    []string{"http://localhost:3000"},
		MaxUploadBytes: 32 << 20,
		LeaseTTL:       leaseTTL,
		WorkerOnline:   60 * time.Second,
	}

	r2Store, err := storage.NewR2(context.Background(), cfg.R2)
	if err != nil {
		t.Fatalf("storage.NewR2: %v", err)
	}

	app := &apphandlers.App{
		Config:  cfg,
		Jobs:    dao.NewJobDAO(db),
		Uploads: dao.NewUploadDAO(db),
		Workers: dao.NewWorkerDAO(db),
		Storage: r2Store,
		Logger:  log.New(io.Discard, "", 0),
	}
	ts := httptest.NewServer(buildHandler(app, false))
	t.Cleanup(ts.Close)
	return ts, r2Mock, apiKey
}

func decodeEnvelope(t *testing.T, resp *http.Response) apiEnvelope {
	t.Helper()
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		b, _ := io.ReadAll(resp.Body)
		t.Fatalf("expected HTTP 200, got %d: %s", resp.StatusCode, string(b))
	}
	var env apiEnvelope
	if err := json.NewDecoder(resp.Body).Decode(&env); err != nil {
		t.Fatalf("decode envelope: %v", err)
	}
	return env
}

func TestAuthMiddlewareAndHealth(t *testing.T) {
	ts, _, apiKey := setupTestServer(t, 60*time.Second)

	// Unauthenticated /health returns 200 "OK".
	resp, err := http.Get(ts.URL + "/health")
	if err != nil {
		t.Fatalf("GET /health: %v", err)
	}
	body, _ := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusOK || string(body) != "OK" {
		t.Fatalf("expected 200 OK on /health, got %d %q", resp.StatusCode, string(body))
	}

	// Missing API key rejected with 401 on /api/health.
	resp, err = http.Get(ts.URL + "/api/health")
	if err != nil {
		t.Fatalf("GET /api/health: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("expected 401 without key, got %d", resp.StatusCode)
	}

	// Valid Bearer header accepted with standard success envelope.
	req, _ := http.NewRequest(http.MethodGet, ts.URL+"/api/health", nil)
	req.Header.Set("Authorization", "Bearer "+apiKey)
	resp, err = http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("GET /api/health with bearer: %v", err)
	}
	env := decodeEnvelope(t, resp)
	if !env.Success {
		t.Fatalf("expected success=true, got %+v", env)
	}

	// Valid X-API-Key header accepted.
	req, _ = http.NewRequest(http.MethodGet, ts.URL+"/api/health", nil)
	req.Header.Set("X-API-Key", apiKey)
	resp, err = http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("GET /api/health with X-API-Key: %v", err)
	}
	env = decodeEnvelope(t, resp)
	if !env.Success {
		t.Fatalf("expected success=true, got %+v", env)
	}
}

func TestJobLifecycleR2BindingAndCascadeDelete(t *testing.T) {
	ts, r2Mock, apiKey := setupTestServer(t, 60*time.Second)

	// 1. External client submits a multipart job with an input image and ref_image.
	var body bytes.Buffer
	mw := multipart.NewWriter(&body)
	_ = mw.WriteField("kind", "video")
	_ = mw.WriteField("prompt", "A red panda skating across ice")
	_ = mw.WriteField("resolution", "544p")
	part1, _ := mw.CreateFormFile("image", "start.png")
	_, _ = part1.Write([]byte("fake-png-input-bytes"))
	part2, _ := mw.CreateFormFile("ref_image", "ref1.png")
	_, _ = part2.Write([]byte("fake-ref-image-bytes"))
	_ = mw.Close()

	req, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/jobs", &body)
	req.Header.Set("Content-Type", mw.FormDataContentType())
	req.Header.Set("Authorization", "Bearer "+apiKey)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("POST /api/jobs: %v", err)
	}
	env := decodeEnvelope(t, resp)
	if !env.Success {
		t.Fatalf("expected success=true, got %+v", env)
	}
	var created map[string]any
	_ = json.Unmarshal(env.Data, &created)

	jobID, _ := created["id"].(string)
	if jobID == "" || created["status"] != protocol.StatusQueued {
		t.Fatalf("unexpected created job: %+v", created)
	}
	if r2Mock.count() != 2 {
		t.Fatalf("expected 2 input files uploaded to R2, got %d", r2Mock.count())
	}

	// 2. Active job cannot be deleted before cancellation -> HTTP 200 with success=false.
	delReq, _ := http.NewRequest(http.MethodDelete, ts.URL+"/api/jobs/"+jobID, nil)
	delReq.Header.Set("X-API-Key", apiKey)
	delResp, _ := http.DefaultClient.Do(delReq)
	delEnv := decodeEnvelope(t, delResp)
	if delEnv.Success {
		t.Fatalf("expected success=false deleting active job")
	}

	// 3. CLI claims the job and downloads input files via /api/files/{id}.
	claimBody, _ := json.Marshal(protocol.ClaimRequest{WorkerID: "gpu-worker-1"})
	claimReq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/worker/claim", bytes.NewReader(claimBody))
	claimReq.Header.Set("Authorization", "Bearer "+apiKey)
	claimReq.Header.Set("Content-Type", "application/json")
	claimResp, err := http.DefaultClient.Do(claimReq)
	if err != nil {
		t.Fatalf("claim: %v", err)
	}
	claimEnv := decodeEnvelope(t, claimResp)
	var claimed protocol.ClaimedJob
	_ = json.Unmarshal(claimEnv.Data, &claimed)
	if claimed.ID != jobID || len(claimed.InputFiles) != 2 {
		t.Fatalf("unexpected claimed job: %+v", claimed)
	}

	for _, inp := range claimed.InputFiles {
		dlReq, _ := http.NewRequest(http.MethodGet, ts.URL+inp.APIURL, nil)
		dlReq.Header.Set("Authorization", "Bearer "+apiKey)
		dlResp, err := http.DefaultClient.Do(dlReq)
		if err != nil {
			t.Fatalf("download input via API: %v", err)
		}
		gotBytes, _ := io.ReadAll(dlResp.Body)
		_ = dlResp.Body.Close()
		if inp.Field == "image" && string(gotBytes) != "fake-png-input-bytes" {
			t.Fatalf("unexpected image bytes: %q", string(gotBytes))
		}
		if inp.Field == "ref_image" && string(gotBytes) != "fake-ref-image-bytes" {
			t.Fatalf("unexpected ref_image bytes: %q", string(gotBytes))
		}
	}

	// 4. CLI uploads generated video + thumb outputs via POST /api/upload bound to jobID.
	uploadOutput := func(category, filename string, data []byte) protocol.UploadResponse {
		var ub bytes.Buffer
		umw := multipart.NewWriter(&ub)
		_ = umw.WriteField("job_id", jobID)
		_ = umw.WriteField("direction", protocol.DirectionOutput)
		_ = umw.WriteField("category", category)
		fp, _ := umw.CreateFormFile("file", filename)
		_, _ = fp.Write(data)
		_ = umw.Close()

		ureq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/upload", &ub)
		ureq.Header.Set("Content-Type", umw.FormDataContentType())
		ureq.Header.Set("Authorization", "Bearer "+apiKey)
		uresp, err := http.DefaultClient.Do(ureq)
		if err != nil {
			t.Fatalf("POST /api/upload: %v", err)
		}
		uenv := decodeEnvelope(t, uresp)
		if !uenv.Success {
			t.Fatalf("upload failed: %+v", uenv)
		}
		var out protocol.UploadResponse
		_ = json.Unmarshal(uenv.Data, &out)
		return out
	}

	videoOut := uploadOutput("videos", "result.mp4", []byte("fake-mp4-video-data"))
	thumbOut := uploadOutput("thumbs", "result.jpg", []byte("fake-jpg-thumb-data"))
	if !strings.HasPrefix(videoOut.URL, "https://cdn.example.com/studio-proxy/jobs/"+jobID+"/outputs/") {
		t.Fatalf("unexpected R2 public URL: %q", videoOut.URL)
	}
	if r2Mock.count() != 4 {
		t.Fatalf("expected 4 total objects in R2, got %d", r2Mock.count())
	}

	// 5. CLI marks job complete.
	studioView, _ := json.Marshal(map[string]any{
		"mode":      "i2v",
		"video_url": videoOut.URL,
		"thumb_url": thumbOut.URL,
	})
	completePayload, _ := json.Marshal(protocol.CompleteRequest{
		WorkerID:    "gpu-worker-1",
		Status:      protocol.StatusDone,
		StudioJobID: "studio123",
		Stage:       "done",
		StudioView:  studioView,
	})
	creq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/worker/jobs/"+jobID+"/complete", bytes.NewReader(completePayload))
	creq.Header.Set("Authorization", "Bearer "+apiKey)
	creq.Header.Set("Content-Type", "application/json")
	cresp, err := http.DefaultClient.Do(creq)
	if err != nil {
		t.Fatalf("complete: %v", err)
	}
	if !decodeEnvelope(t, cresp).Success {
		t.Fatalf("complete failed")
	}

	// Verify GET /api/jobs pagination envelope.
	listReq, _ := http.NewRequest(http.MethodGet, ts.URL+"/api/jobs?page=1&page_size=20", nil)
	listReq.Header.Set("Authorization", "Bearer "+apiKey)
	listResp, _ := http.DefaultClient.Do(listReq)
	listEnv := decodeEnvelope(t, listResp)
	var pageData struct {
		List     []map[string]any `json:"list"`
		Total    int              `json:"total"`
		Page     int              `json:"page"`
		PageSize int              `json:"page_size"`
	}
	_ = json.Unmarshal(listEnv.Data, &pageData)
	if pageData.Total != 1 || pageData.Page != 1 || pageData.PageSize != 20 || len(pageData.List) != 1 {
		t.Fatalf("unexpected list response: %+v", pageData)
	}

	// 6. DELETE /api/jobs/{id} removes all 4 R2 objects and DB rows.
	delReq, _ = http.NewRequest(http.MethodDelete, ts.URL+"/api/jobs/"+jobID, nil)
	delReq.Header.Set("Authorization", "Bearer "+apiKey)
	delResp, _ = http.DefaultClient.Do(delReq)
	delEnv = decodeEnvelope(t, delResp)
	if !delEnv.Success {
		t.Fatalf("delete failed: %+v", delEnv)
	}
	var delData map[string]any
	_ = json.Unmarshal(delEnv.Data, &delData)
	if int(delData["deleted_files"].(float64)) != 4 {
		t.Fatalf("expected deleted_files=4, got %v", delData["deleted_files"])
	}
	if r2Mock.count() != 0 {
		t.Fatalf("expected 0 objects left in R2 after job delete, got %d", r2Mock.count())
	}

	// Confirm job is gone (success=false).
	getReq, _ := http.NewRequest(http.MethodGet, ts.URL+"/api/jobs/"+jobID, nil)
	getReq.Header.Set("Authorization", "Bearer "+apiKey)
	getResp, _ := http.DefaultClient.Do(getReq)
	if decodeEnvelope(t, getResp).Success {
		t.Fatalf("expected success=false after job delete")
	}
}

func TestLeaseExpirationReclaimAndCancel(t *testing.T) {
	ts, _, apiKey := setupTestServer(t, 1*time.Second)

	req, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/jobs", strings.NewReader(`{"kind":"image","prompt":"blue cat"}`))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+apiKey)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("create job: %v", err)
	}
	env := decodeEnvelope(t, resp)
	var created map[string]any
	_ = json.Unmarshal(env.Data, &created)
	jobID := created["id"].(string)

	claim := func(workerID string) *protocol.ClaimedJob {
		b, _ := json.Marshal(protocol.ClaimRequest{WorkerID: workerID})
		r, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/worker/claim", bytes.NewReader(b))
		r.Header.Set("Authorization", "Bearer "+apiKey)
		r.Header.Set("Content-Type", "application/json")
		res, err := http.DefaultClient.Do(r)
		if err != nil {
			t.Fatalf("claim: %v", err)
		}
		ce := decodeEnvelope(t, res)
		if !ce.Success || len(ce.Data) == 0 || string(ce.Data) == "null" {
			return nil
		}
		var cj protocol.ClaimedJob
		_ = json.Unmarshal(ce.Data, &cj)
		return &cj
	}

	j1 := claim("worker-1")
	if j1 == nil || j1.ID != jobID {
		t.Fatalf("worker-1 should have claimed %s", jobID)
	}

	hbBytes, _ := json.Marshal(protocol.HeartbeatRequest{WorkerID: "worker-1", StudioJobID: "st-999"})
	hbReq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/worker/jobs/"+jobID+"/heartbeat", bytes.NewReader(hbBytes))
	hbReq.Header.Set("Authorization", "Bearer "+apiKey)
	hbReq.Header.Set("Content-Type", "application/json")
	hbResp, _ := http.DefaultClient.Do(hbReq)
	_ = decodeEnvelope(t, hbResp)

	time.Sleep(2200 * time.Millisecond)

	j2 := claim("worker-2")
	if j2 == nil || j2.ID != jobID || j2.StudioJobID != "st-999" {
		t.Fatalf("expected worker-2 to reclaim job with studio_job_id=st-999, got %+v", j2)
	}

	cancelReq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/jobs/"+jobID+"/cancel", nil)
	cancelReq.Header.Set("Authorization", "Bearer "+apiKey)
	cancelResp, _ := http.DefaultClient.Do(cancelReq)
	if !decodeEnvelope(t, cancelResp).Success {
		t.Fatalf("expected cancel success=true")
	}

	hb2Bytes, _ := json.Marshal(protocol.HeartbeatRequest{WorkerID: "worker-2"})
	hb2Req, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/worker/jobs/"+jobID+"/heartbeat", bytes.NewReader(hb2Bytes))
	hb2Req.Header.Set("Authorization", "Bearer "+apiKey)
	hb2Req.Header.Set("Content-Type", "application/json")
	hb2Resp, _ := http.DefaultClient.Do(hb2Req)
	hb2Env := decodeEnvelope(t, hb2Resp)
	var hbOut protocol.HeartbeatResponse
	_ = json.Unmarshal(hb2Env.Data, &hbOut)
	if !hbOut.CancelRequested {
		t.Fatalf("expected cancel_requested=true on heartbeat")
	}
}

func TestExpiredJobAutoCleanup(t *testing.T) {
	r2Mock := newMockR2Server(t)
	dbPath := filepath.Join(t.TempDir(), "proxy.db")
	db, err := dao.Open(dbPath)
	if err != nil {
		t.Fatalf("dao.Open: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })

	cfg := config.Config{
		R2: config.R2Config{
			Endpoint:        r2Mock.srv.URL,
			AccessKeyID:     "test-access-key",
			SecretAccessKey: "test-secret-key",
			Bucket:          "test-bucket",
			PublicBaseURL:   "https://cdn.example.com",
			KeyPrefix:       config.DefaultR2KeyPrefix,
		},
		JobRetention:    24 * time.Hour,
		CleanupInterval: 24 * time.Hour,
	}
	r2Store, err := storage.NewR2(context.Background(), cfg.R2)
	if err != nil {
		t.Fatalf("storage.NewR2: %v", err)
	}

	app := &apphandlers.App{
		Config:  cfg,
		Jobs:    dao.NewJobDAO(db),
		Uploads: dao.NewUploadDAO(db),
		Workers: dao.NewWorkerDAO(db),
		Storage: r2Store,
		Logger:  log.New(io.Discard, "", 0),
	}

	ctx := context.Background()
	now := dao.NowFloat()
	oldFinished := now - (25 * time.Hour).Seconds()
	recentFinished := now - (2 * time.Hour).Seconds()

	seedJob := func(id, status string, finishedAt *float64, files int) {
		t.Helper()
		var uploads []models.Upload
		for i := 0; i < files; i++ {
			key := r2Store.BuildKey("outputs", id, "file.bin")
			data := []byte("payload-" + id)
			pubURL, err := r2Store.Put(ctx, key, bytes.NewReader(data), int64(len(data)), "application/octet-stream")
			if err != nil {
				t.Fatalf("r2 Put: %v", err)
			}
			uploads = append(uploads, models.Upload{
				JobID:       id,
				Direction:   protocol.DirectionOutput,
				Category:    "outputs",
				Filename:    "file.bin",
				ContentType: "application/octet-stream",
				Size:        int64(len(data)),
				ObjectKey:   key,
				PublicURL:   pubURL,
			})
		}
		createdAt := now - (48 * time.Hour).Seconds()
		job := &models.Job{
			ID:         id,
			Endpoint:   "/api/jobs",
			Kind:       "image",
			Prompt:     "test " + id,
			Status:     status,
			CreatedAt:  createdAt,
			FinishedAt: finishedAt,
		}
		if err := app.Jobs.Create(ctx, job, uploads); err != nil {
			t.Fatalf("Jobs.Create %s: %v", id, err)
		}
	}

	// Expired terminal jobs -> should be deleted with their R2 files.
	seedJob("old-done", protocol.StatusDone, &oldFinished, 2)
	seedJob("old-failed", protocol.StatusFailed, &oldFinished, 1)
	seedJob("old-canceled", protocol.StatusCanceled, &oldFinished, 1)
	// Recent finished job -> must remain intact.
	seedJob("recent-done", protocol.StatusDone, &recentFinished, 1)
	// Active jobs -> must never be deleted regardless of age.
	seedJob("active-queued", protocol.StatusQueued, nil, 1)
	seedJob("active-running", protocol.StatusRunning, nil, 1)

	if r2Mock.count() != 7 {
		t.Fatalf("expected 7 R2 objects before cleanup, got %d", r2Mock.count())
	}

	loopCtx, cancel := context.WithCancel(ctx)
	doneCh := startCleanupLoop(loopCtx, app, 24*time.Hour, 50*time.Millisecond)

	// Wait until the startup sweep removes the 3 expired jobs (4 R2 objects).
	deadline := time.Now().Add(3 * time.Second)
	for time.Now().Before(deadline) {
		if r2Mock.count() == 3 {
			break
		}
		time.Sleep(15 * time.Millisecond)
	}
	cancel()
	select {
	case <-doneCh:
	case <-time.After(2 * time.Second):
		t.Fatalf("cleanup goroutine did not exit after context cancellation")
	}

	if r2Mock.count() != 3 {
		t.Fatalf("expected 3 R2 objects remaining after cleanup, got %d", r2Mock.count())
	}

	for _, id := range []string{"old-done", "old-failed", "old-canceled"} {
		exists, err := app.Jobs.Exists(ctx, id)
		if err != nil {
			t.Fatalf("Exists(%s): %v", id, err)
		}
		if exists {
			t.Fatalf("expected expired job %s to be deleted", id)
		}
	}
	for _, id := range []string{"recent-done", "active-queued", "active-running"} {
		exists, err := app.Jobs.Exists(ctx, id)
		if err != nil {
			t.Fatalf("Exists(%s): %v", id, err)
		}
		if !exists {
			t.Fatalf("expected non-expired/active job %s to remain", id)
		}
	}
}
