package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"mime/multipart"
	"net/http"
	"net/textproto"
	"os"
	"strings"
	"time"
)

// LocalUploadFile points to a temporary local file ready to stream to MiniMax-H3 Studio.
type LocalUploadFile struct {
	Field       string
	Filename    string
	ContentType string
	Path        string
}

// StudioJobSnapshot holds parsed status fields plus the raw job JSON returned by Studio.
type StudioJobSnapshot struct {
	ID       string
	Status   string
	Stage    string
	Progress *float64
	Error    string
	Raw      json.RawMessage
}

// StudioClient communicates with a local MiniMax-H3 Studio instance.
type StudioClient struct {
	baseURL    string
	password   string
	httpClient *http.Client
	fileClient *http.Client
}

// NewStudioClient constructs a StudioClient.
func NewStudioClient(baseURL, password string) *StudioClient {
	return &StudioClient{
		baseURL:  strings.TrimRight(baseURL, "/"),
		password: strings.TrimSpace(password),
		httpClient: &http.Client{
			Timeout: 30 * time.Second,
		},
		fileClient: &http.Client{},
	}
}

func (c *StudioClient) setAuth(req *http.Request) {
	if c.password != "" {
		req.Header.Set("Authorization", "Bearer "+c.password)
	}
}

func (c *StudioClient) Health(ctx context.Context) (json.RawMessage, error) {
	return c.getRawJSON(ctx, "/api/health")
}

func (c *StudioClient) Presets(ctx context.Context) (json.RawMessage, error) {
	return c.getRawJSON(ctx, "/api/presets")
}

func (c *StudioClient) getRawJSON(ctx context.Context, path string) (json.RawMessage, error) {
	targetURL := c.baseURL + path
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, targetURL, nil)
	if err != nil {
		return nil, err
	}
	c.setAuth(req)

	resp, err := c.httpClient.Do(req)
	if err != nil {
		log.Printf("ERROR HTTP GET %s failed: %v", targetURL, err)
		return nil, err
	}
	defer resp.Body.Close()
	log.Printf("INFO HTTP GET %s status=%d", targetURL, resp.StatusCode)

	return decodeEnvelopeResponse(http.MethodGet, targetURL, resp)
}

// SubmitMultipart forwards a multipart form submission to Studio and returns the created job snapshot.
func (c *StudioClient) SubmitMultipart(ctx context.Context, endpoint string, fields map[string][]string, files []LocalUploadFile) (*StudioJobSnapshot, error) {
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

		for key, vals := range fields {
			for _, v := range vals {
				if writeErr = mw.WriteField(key, v); writeErr != nil {
					return
				}
			}
		}

		for _, lf := range files {
			f, err := os.Open(lf.Path)
			if err != nil {
				writeErr = err
				return
			}
			partHeader := make(textproto.MIMEHeader)
			safeField := strings.NewReplacer(`"`, "_", "\r", "", "\n", "").Replace(lf.Field)
			safeName := strings.NewReplacer(`"`, "_", "\r", "", "\n", "").Replace(lf.Filename)
			if safeName == "" {
				safeName = "file.bin"
			}
			partHeader.Set("Content-Disposition", fmt.Sprintf(`form-data; name="%s"; filename="%s"`, safeField, safeName))
			if lf.ContentType != "" {
				partHeader.Set("Content-Type", lf.ContentType)
			} else {
				partHeader.Set("Content-Type", "application/octet-stream")
			}
			part, err := mw.CreatePart(partHeader)
			if err != nil {
				_ = f.Close()
				writeErr = err
				return
			}
			_, copyErr := io.Copy(part, f)
			_ = f.Close()
			if copyErr != nil {
				writeErr = copyErr
				return
			}
		}
	}()

	targetURL := c.baseURL + endpoint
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
	return parseStudioJobPayload(data)
}

func (c *StudioClient) GetJob(ctx context.Context, studioJobID string) (*StudioJobSnapshot, error) {
	targetURL := c.baseURL + "/api/jobs/" + studioJobID
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, targetURL, nil)
	if err != nil {
		return nil, err
	}
	c.setAuth(req)

	resp, err := c.httpClient.Do(req)
	if err != nil {
		log.Printf("ERROR HTTP GET %s failed: %v", targetURL, err)
		return nil, err
	}
	defer resp.Body.Close()

	data, err := decodeEnvelopeResponse(http.MethodGet, targetURL, resp)
	if err != nil {
		return nil, err
	}
	return parseStudioJobPayload(data)
}

func (c *StudioClient) CancelJob(ctx context.Context, studioJobID string) error {
	targetURL := c.baseURL + "/api/jobs/" + studioJobID + "/cancel"
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, targetURL, nil)
	if err != nil {
		return err
	}
	c.setAuth(req)

	resp, err := c.httpClient.Do(req)
	if err != nil {
		log.Printf("ERROR HTTP POST %s failed: %v", targetURL, err)
		return err
	}
	defer resp.Body.Close()
	log.Printf("INFO HTTP POST %s status=%d", targetURL, resp.StatusCode)

	_, err = decodeEnvelopeResponse(http.MethodPost, targetURL, resp)
	return err
}

func (c *StudioClient) DownloadFile(ctx context.Context, studioPath string) (io.ReadCloser, string, error) {
	fullURL := studioPath
	if !strings.HasPrefix(studioPath, "http://") && !strings.HasPrefix(studioPath, "https://") {
		fullURL = c.baseURL + "/" + strings.TrimLeft(studioPath, "/")
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, fullURL, nil)
	if err != nil {
		return nil, "", err
	}
	c.setAuth(req)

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
	return resp.Body, resp.Header.Get("Content-Type"), nil
}

func parseStudioJobPayload(raw json.RawMessage) (*StudioJobSnapshot, error) {
	var fields struct {
		ID       string   `json:"id"`
		Status   string   `json:"status"`
		Stage    string   `json:"stage"`
		Progress *float64 `json:"progress"`
		Error    string   `json:"error"`
	}
	if err := json.Unmarshal(raw, &fields); err != nil {
		return nil, fmt.Errorf("decode Studio job payload: %w", err)
	}
	return &StudioJobSnapshot{
		ID:       fields.ID,
		Status:   fields.Status,
		Stage:    fields.Stage,
		Progress: fields.Progress,
		Error:    fields.Error,
		Raw:      raw,
	}, nil
}
