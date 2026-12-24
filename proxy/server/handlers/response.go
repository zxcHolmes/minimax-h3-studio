package handlers

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"

	"minimax-h3-proxy/server/config"
	"minimax-h3-proxy/server/dao"
	"minimax-h3-proxy/server/storage"
)

// App bundles handler dependencies.
type App struct {
	Config  config.Config
	Jobs    *dao.JobDAO
	Uploads *dao.UploadDAO
	Workers *dao.WorkerDAO
	Storage storage.ObjectStorage
	Logger  *log.Logger
}

// RespondWithJSON writes a standard HTTP 200 success envelope with data.
func RespondWithJSON(w http.ResponseWriter, data any) {
	writeEnvelope(w, map[string]any{
		"success": true,
		"data":    data,
	})
}

// RespondWithMessage writes a standard HTTP 200 success envelope with a message.
func RespondWithMessage(w http.ResponseWriter, message string) {
	writeEnvelope(w, map[string]any{
		"success": true,
		"message": message,
	})
}

// RespondWithError writes a standard HTTP 200 failure envelope with a user-friendly message.
func RespondWithError(w http.ResponseWriter, message string) {
	writeEnvelope(w, map[string]any{
		"success": false,
		"message": message,
	})
}

func (a *App) respondInternalError(w http.ResponseWriter, contextMsg string, err error) {
	if a.Logger != nil {
		a.Logger.Printf("ERROR %s: %v", contextMsg, err)
	}
	RespondWithError(w, contextMsg)
}

func writeEnvelope(w http.ResponseWriter, payload map[string]any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	_ = json.NewEncoder(w).Encode(payload)
}

func decodeJSONBody(r *http.Request, maxBytes int64, dst any) error {
	dec := json.NewDecoder(io.LimitReader(r.Body, maxBytes))
	if err := dec.Decode(dst); err != nil {
		if errors.Is(err, io.EOF) {
			return errors.New("request body is required")
		}
		return fmt.Errorf("invalid JSON body: %w", err)
	}
	return nil
}
