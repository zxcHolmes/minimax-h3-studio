package handlers

import (
	"context"
	"errors"
	"fmt"
	"io"
	"mime"
	"net/http"
	"strconv"
	"strings"

	"github.com/gorilla/mux"

	"minimax-h3-proxy/internal/protocol"
	"minimax-h3-proxy/server/dao"
	"minimax-h3-proxy/server/models"
	"minimax-h3-proxy/server/storage"
)

// Upload stores a file in Cloudflare R2 (typically a CLI output artifact) and binds it to job_id.
func (a *App) Upload(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, a.Config.MaxUploadBytes)

	mr, err := r.MultipartReader()
	if err != nil {
		RespondWithError(w, "multipart/form-data is required")
		return
	}

	var (
		jobID        string
		category     string
		overrideName string
		direction    string

		hasFile     bool
		tmpFile     interface {
			io.ReadSeeker
			Close() error
		}
		tmpCleanup  func()
		origName    string
		partCT      string
		sniffedCT   string
		writtenSize int64
	)

	defer func() {
		if tmpCleanup != nil {
			tmpCleanup()
		}
	}()

	for {
		part, err := mr.NextPart()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			RespondWithError(w, "invalid multipart upload payload")
			return
		}

		name := part.FormName()
		isFile := part.FileName() != "" || name == "file"
		if isFile {
			if hasFile {
				_ = part.Close()
				RespondWithError(w, "only one file per upload request is supported")
				return
			}
			origName = part.FileName()
			partCT = part.Header.Get("Content-Type")
			f, size, sniffed, cleanup, spillErr := storage.SpillToTemp(part)
			_ = part.Close()
			if spillErr != nil {
				if a.Logger != nil {
					a.Logger.Printf("ERROR spill upload part: %v", spillErr)
				}
				RespondWithError(w, "failed to read uploaded file")
				return
			}
			tmpFile = f
			tmpCleanup = cleanup
			writtenSize = size
			sniffedCT = sniffed
			hasFile = true
			continue
		}

		valBytes, err := io.ReadAll(io.LimitReader(part, 16*1024))
		_ = part.Close()
		if err != nil {
			RespondWithError(w, "failed to read form field")
			return
		}
		val := strings.TrimSpace(string(valBytes))
		switch name {
		case "job_id":
			jobID = val
		case "category":
			category = val
		case "filename":
			overrideName = val
		case "direction":
			direction = val
		}
	}

	if !hasFile {
		RespondWithError(w, "missing multipart file field")
		return
	}

	if jobID != "" {
		exists, err := a.Jobs.Exists(r.Context(), jobID)
		if err != nil {
			a.respondInternalError(w, "failed to verify job_id", err)
			return
		}
		if !exists {
			RespondWithError(w, "job_id not found")
			return
		}
	}

	switch direction {
	case "", "outputs":
		if jobID != "" {
			direction = protocol.DirectionOutput
		} else {
			direction = protocol.DirectionGeneral
		}
	case "inputs":
		direction = protocol.DirectionInput
	case protocol.DirectionInput, protocol.DirectionOutput, protocol.DirectionGeneral:
	default:
		RespondWithError(w, "direction must be input, output, or general")
		return
	}

	if category == "" {
		category = "files"
	}
	filename := overrideName
	if filename == "" {
		filename = origName
	}
	safeName := storage.SanitizeFilename(filename)
	ct := chooseContentType(partCT, sniffedCT, safeName)

	keyDir := direction
	if direction == protocol.DirectionInput {
		keyDir = "inputs"
	} else if direction == protocol.DirectionOutput {
		keyDir = "outputs"
	}
	objectKey := a.Storage.BuildKey(keyDir, jobID, safeName)

	publicURL, err := a.Storage.Put(r.Context(), objectKey, tmpFile, writtenSize, ct)
	if err != nil {
		a.respondInternalError(w, "failed to upload file to storage", err)
		return
	}

	rec := &models.Upload{
		ID:          storage.NewRandomID(8),
		JobID:       jobID,
		Direction:   direction,
		Category:    category,
		Filename:    safeName,
		ContentType: ct,
		Size:        writtenSize,
		ObjectKey:   objectKey,
		PublicURL:   publicURL,
	}
	if err := a.Uploads.Create(r.Context(), rec); err != nil {
		_ = a.Storage.Delete(context.Background(), objectKey)
		a.respondInternalError(w, "failed to record uploaded file", err)
		return
	}

	RespondWithJSON(w, rec.ToProtocol())
}

// DownloadFile streams an R2-stored object through the authenticated proxy server API.
func (a *App) DownloadFile(w http.ResponseWriter, r *http.Request) {
	id := mux.Vars(r)["id"]
	rec, err := a.Uploads.Get(r.Context(), id)
	if errors.Is(err, dao.ErrNotFound) {
		RespondWithError(w, "file not found")
		return
	}
	if err != nil {
		a.respondInternalError(w, "failed to load file metadata", err)
		return
	}

	body, ct, size, err := a.Storage.Get(r.Context(), rec.ObjectKey)
	if errors.Is(err, storage.ErrObjectNotFound) {
		RespondWithError(w, "file not found in storage")
		return
	}
	if err != nil {
		a.respondInternalError(w, "failed to download file from storage", err)
		return
	}
	defer body.Close()

	if rec.ContentType != "" {
		ct = rec.ContentType
	}
	if ct != "" {
		w.Header().Set("Content-Type", ct)
	}
	if size >= 0 {
		w.Header().Set("Content-Length", strconv.FormatInt(size, 10))
	} else if rec.Size > 0 {
		w.Header().Set("Content-Length", strconv.FormatInt(rec.Size, 10))
	}
	w.Header().Set("Content-Disposition", fmt.Sprintf(`inline; filename="%s"`, storage.SanitizeFilename(rec.Filename)))
	w.WriteHeader(http.StatusOK)
	_, _ = io.Copy(w, body)
}

func chooseContentType(headerCT, sniffedCT, filename string) string {
	if headerCT != "" && headerCT != "application/octet-stream" {
		return headerCT
	}
	if ext := extFromName(filename); ext != "" {
		if byExt := mime.TypeByExtension(ext); byExt != "" {
			return byExt
		}
	}
	if sniffedCT != "" {
		return sniffedCT
	}
	return "application/octet-stream"
}

func extFromName(name string) string {
	idx := strings.LastIndex(name, ".")
	if idx < 0 {
		return ""
	}
	return strings.ToLower(name[idx:])
}
