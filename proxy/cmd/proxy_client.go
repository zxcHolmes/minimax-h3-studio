package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"mime/multipart"
	"net/http"
	"net/textproto"
	"strings"
	"time"

	"minimax-h3-proxy/internal/protocol"
)

type apiEnvelope struct {
	Success *bool           `json:"success"`
	Data    json.RawMessage `json:"data"`
	Message string          `json:"message"`
	Error   string          `json:"error"`
}

// ProxyClient talks to the public proxy server API.
type ProxyClient struct {
	baseURL    string
	apiKey     string
	httpClient *http.Client
	fileClient *http.Client
}

// NewProxyClient builds a client for the public proxy server.
func NewProxyClient(baseURL, apiKey string) *ProxyClient {
	return &ProxyClient{
		baseURL: strings.TrimRight(baseURL, "/"),
		apiKey:  apiKey,
		httpClient: &http.Client{
			Timeout: 30 * time.Second,
		},
		fileClient: &http.Client{},
	}
}

func (c *ProxyClient) setAuth(req *http.Request) {
	req.Header.Set("Authorization", "Bearer "+c.apiKey)
	req.Header.Set("X-API-Key", c.apiKey)
}

func (c *ProxyClient) Register(ctx context.Context, payload protocol.WorkerRegisterRequest) error {
	return c.postJSON(ctx, "/api/worker/register", payload, nil)
}

func (c *ProxyClient) Claim(ctx context.Context, workerID string) (*protocol.ClaimedJob, error) {
	bodyBytes, err := json.Marshal(protocol.ClaimRequest{WorkerID: workerID})
	if err != nil {
		return nil, err
	}
	targetURL := c.baseURL + "/api/worker/claim"
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, targetURL, bytes.NewReader(bodyBytes))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	c.setAuth(req)

	resp, err := c.httpClient.Do(req)
	if err != nil {
		log.Printf("ERROR HTTP %s %s failed: %v", http.MethodPost, targetURL, err)
		return nil, err
	}
	defer resp.Body.Close()

	if resp.StatusCode == http.StatusNoContent {
		return nil, nil
	}
	data, err := decodeEnvelopeResponse(http.MethodPost, targetURL, resp)
	if err != nil {
		return nil, err
	}
	if len(data) == 0 || string(data) == "null" {
		return nil, nil
	}
	var claimed protocol.ClaimedJob
	if err := json.Unmarshal(data, &claimed); err != nil {
		return nil, fmt.Errorf("decode claimed job: %w", err)
	}
	return &claimed, nil
}

func (c *ProxyClient) Heartbeat(ctx context.Context, jobID string, payload protocol.HeartbeatRequest) (*protocol.HeartbeatResponse, error) {
	var out protocol.HeartbeatResponse
	if err := c.postJSON(ctx, "/api/worker/jobs/"+jobID+"/heartbeat", payload, &out); err != nil {
		return nil, err
	}
	return &out, nil
}

func (c *ProxyClient) Complete(ctx context.Context, jobID string, payload protocol.CompleteRequest) error {
	return c.postJSON(ctx, "/api/worker/jobs/"+jobID+"/complete", payload, nil)
}

func (c *ProxyClient) DownloadFile(ctx context.Context, relOrFullURL string) (io.ReadCloser, string, error) {
	isServerURL := !strings.HasPrefix(relOrFullURL, "http://") && !strings.HasPrefix(relOrFullURL, "https://")
	fullURL := relOrFullURL
	if isServerURL {
		fullURL = c.baseURL + "/" + strings.TrimLeft(relOrFullURL, "/")
	} else if strings.HasPrefix(relOrFullURL, c.baseURL+"/") || relOrFullURL == c.baseURL {
		isServerURL = true
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, fullURL, nil)
	if err != nil {
		return nil, "", err
	}
	if isServerURL {
		c.setAuth(req)
	}

	resp, err := c.fileClient.Do(req)
	if err != nil {
		log.Printf("ERROR HTTP GET %s failed: %v", fullURL, err)
		return nil, "", err
	}
	log.Printf("INFO HTTP GET %s status=%d", fullURL, resp.StatusCode)
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		defer resp.Body.Close()
		return nil, "", readHTTPError(resp)
	}
	// If the server returned a standard JSON error envelope on HTTP 200, surface the message.
	ct := resp.Header.Get("Content-Type")
	if isServerURL && strings.Contains(ct, "application/json") {
		body, _ := io.ReadAll(io.LimitReader(resp.Body, 16*1024))
		_ = resp.Body.Close()
		var env apiEnvelope
		if err := json.Unmarshal(body, &env); err == nil && env.Success != nil && !*env.Success {
			msg := env.Message
			if msg == "" {
				msg = "file download failed"
			}
			return nil, "", &httpStatusError{StatusCode: http.StatusNotFound, Message: msg}
		}
		return io.NopCloser(bytes.NewReader(body)), ct, nil
	}
	return resp.Body, ct, nil
}

// UploadFile streams a file from r to POST /api/upload without buffering the entire payload in memory.
func (c *ProxyClient) UploadFile(ctx context.Context, jobID, category, filename, contentType string, r io.Reader) (*protocol.UploadResponse, error) {
	pr, pw := io.Pipe()
	mw := multipart.NewWriter(pw)

	go func() {
		var writeErr error
		defer func() {
			if closeErr := mw.Close(); writeErr == nil && closeErr != nil {
				writeErr = closeErr
			}
			_ = pw.CloseWithError(writeErr)
		}()

		if jobID != "" {
			if writeErr = mw.WriteField("job_id", jobID); writeErr != nil {
				return
			}
		}
		if category != "" {
			if writeErr = mw.WriteField("category", category); writeErr != nil {
				return
			}
		}
		if writeErr = mw.WriteField("direction", protocol.DirectionOutput); writeErr != nil {
			return
		}
		if filename != "" {
			if writeErr = mw.WriteField("filename", filename); writeErr != nil {
				return
			}
		}

		partHeader := make(textproto.MIMEHeader)
		safeName := strings.NewReplacer(`"`, "_", "\r", "", "\n", "").Replace(filename)
		if safeName == "" {
			safeName = "file.bin"
		}
		partHeader.Set("Content-Disposition", fmt.Sprintf(`form-data; name="file"; filename="%s"`, safeName))
		if contentType != "" {
			partHeader.Set("Content-Type", contentType)
		} else {
			partHeader.Set("Content-Type", "application/octet-stream")
		}
		part, err := mw.CreatePart(partHeader)
		if err != nil {
			writeErr = err
			return
		}
		if _, err := io.Copy(part, r); err != nil {
			writeErr = err
			return
		}
	}()

	targetURL := c.baseURL + "/api/upload"
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, targetURL, pr)
	if err != nil {
		_ = pr.Close()
		return nil, err
	}
	req.Header.Set("Content-Type", mw.FormDataContentType())
	c.setAuth(req)

	resp, err := c.fileClient.Do(req)
	if err != nil {
		log.Printf("ERROR HTTP POST %s failed: %v", targetURL, err)
		return nil, err
	}
	defer resp.Body.Close()
	log.Printf("INFO HTTP POST %s status=%d", targetURL, resp.StatusCode)

	data, err := decodeEnvelopeResponse(http.MethodPost, targetURL, resp)
	if err != nil {
		return nil, err
	}
	var uploaded protocol.UploadResponse
	if err := json.Unmarshal(data, &uploaded); err != nil {
		return nil, fmt.Errorf("decode upload response: %w", err)
	}
	return &uploaded, nil
}

func (c *ProxyClient) postJSON(ctx context.Context, path string, payload any, dst any) error {
	bodyBytes, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	targetURL := c.baseURL + path
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, targetURL, bytes.NewReader(bodyBytes))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	c.setAuth(req)

	resp, err := c.httpClient.Do(req)
	if err != nil {
		log.Printf("ERROR HTTP POST %s failed: %v", targetURL, err)
		return err
	}
	defer resp.Body.Close()

	data, err := decodeEnvelopeResponse(http.MethodPost, targetURL, resp)
	if err != nil {
		return err
	}
	if dst != nil && len(data) > 0 && string(data) != "null" {
		if err := json.Unmarshal(data, dst); err != nil {
			return fmt.Errorf("decode response from %s: %w", path, err)
		}
	}
	return nil
}

func decodeEnvelopeResponse(method, url string, resp *http.Response) (json.RawMessage, error) {
	body, err := io.ReadAll(io.LimitReader(resp.Body, 8<<20))
	if err != nil {
		log.Printf("ERROR HTTP %s %s read body failed: %v", method, url, err)
		return nil, err
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		log.Printf("ERROR HTTP %s %s status=%d body=%s", method, url, resp.StatusCode, string(body))
		return nil, parseErrorBody(resp.StatusCode, resp.Status, body)
	}
	var env apiEnvelope
	if err := json.Unmarshal(body, &env); err != nil {
		log.Printf("ERROR HTTP %s %s invalid JSON body=%s", method, url, string(body))
		return nil, fmt.Errorf("invalid JSON response from %s: %w", url, err)
	}
	if env.Success != nil {
		if !*env.Success {
			msg := env.Message
			if msg == "" {
				msg = env.Error
			}
			if msg == "" {
				msg = "request failed"
			}
			log.Printf("ERROR HTTP %s %s success=false message=%q", method, url, msg)
			code := resp.StatusCode
			if strings.Contains(strings.ToLower(msg), "not found") {
				code = http.StatusNotFound
			}
			return nil, &httpStatusError{StatusCode: code, Message: msg}
		}
		return env.Data, nil
	}
	return json.RawMessage(body), nil
}

type httpStatusError struct {
	StatusCode int
	Message    string
}

func (e *httpStatusError) Error() string {
	return fmt.Sprintf("HTTP %d: %s", e.StatusCode, e.Message)
}

func readHTTPError(resp *http.Response) error {
	body, _ := io.ReadAll(io.LimitReader(resp.Body, 16*1024))
	return parseErrorBody(resp.StatusCode, resp.Status, body)
}

func parseErrorBody(statusCode int, statusText string, body []byte) error {
	var parsed map[string]any
	if err := json.Unmarshal(body, &parsed); err == nil {
		if msg, ok := parsed["message"].(string); ok && msg != "" {
			return &httpStatusError{StatusCode: statusCode, Message: msg}
		}
		if msg, ok := parsed["error"].(string); ok && msg != "" {
			return &httpStatusError{StatusCode: statusCode, Message: msg}
		}
	}
	msg := strings.TrimSpace(string(body))
	if msg == "" {
		msg = statusText
	}
	return &httpStatusError{StatusCode: statusCode, Message: msg}
}
