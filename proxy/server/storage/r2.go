package storage

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path"
	"strings"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	awsconfig "github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/credentials"
	"github.com/aws/aws-sdk-go-v2/service/s3"
	"github.com/aws/smithy-go"

	"minimax-h3-proxy/server/config"
)

// ErrObjectNotFound is returned when an R2 object does not exist.
var ErrObjectNotFound = errors.New("object not found")

// ObjectStorage abstracts Cloudflare R2 object persistence.
type ObjectStorage interface {
	Put(ctx context.Context, key string, body io.ReadSeeker, size int64, contentType string) (publicURL string, err error)
	Get(ctx context.Context, key string) (body io.ReadCloser, contentType string, size int64, err error)
	Delete(ctx context.Context, key string) error
	BuildKey(direction, jobID, filename string) string
	PublicURL(key string) string
}

// R2Storage stores uploaded job inputs and outputs in Cloudflare R2 via the S3 API.
type R2Storage struct {
	client        *s3.Client
	bucket        string
	publicBaseURL string
	keyPrefix     string
}

// NewR2 initializes an S3 client targeting Cloudflare R2.
func NewR2(ctx context.Context, cfg config.R2Config) (*R2Storage, error) {
	if err := cfg.Validate(); err != nil {
		return nil, err
	}

	awsCfg, err := awsconfig.LoadDefaultConfig(ctx,
		awsconfig.WithCredentialsProvider(credentials.NewStaticCredentialsProvider(
			cfg.AccessKeyID,
			cfg.SecretAccessKey,
			"",
		)),
		awsconfig.WithRegion("auto"),
		awsconfig.WithRequestChecksumCalculation(aws.RequestChecksumCalculationWhenRequired),
		awsconfig.WithResponseChecksumValidation(aws.ResponseChecksumValidationWhenRequired),
	)
	if err != nil {
		return nil, fmt.Errorf("load R2 AWS config: %w", err)
	}

	client := s3.NewFromConfig(awsCfg, func(o *s3.Options) {
		o.BaseEndpoint = aws.String(cfg.Endpoint)
		o.UsePathStyle = true
	})

	return &R2Storage{
		client:        client,
		bucket:        cfg.Bucket,
		publicBaseURL: strings.TrimRight(cfg.PublicBaseURL, "/"),
		keyPrefix:     strings.Trim(cfg.KeyPrefix, "/"),
	}, nil
}

// BuildKey generates a collision-free object key bound to a job under keyPrefix.
func (r *R2Storage) BuildKey(direction, jobID, filename string) string {
	safeName := SanitizeFilename(filename)
	ext := path.Ext(safeName)
	leaf := fmt.Sprintf("%d-%s%s", time.Now().Unix(), NewRandomID(8), ext)

	var parts []string
	if r.keyPrefix != "" {
		parts = append(parts, r.keyPrefix)
	}
	dirSeg := SanitizeSegment(direction)
	if dirSeg == "" {
		dirSeg = "general"
	}
	jobSeg := SanitizeSegment(jobID)
	if jobSeg != "" {
		parts = append(parts, "jobs", jobSeg, dirSeg, leaf)
	} else {
		parts = append(parts, "uploads", dirSeg, leaf)
	}
	return path.Join(parts...)
}

// PublicURL constructs the public R2 URL for an object key.
func (r *R2Storage) PublicURL(key string) string {
	return r.publicBaseURL + "/" + strings.TrimLeft(key, "/")
}

// Put uploads a seekable stream to Cloudflare R2 and returns its public URL.
func (r *R2Storage) Put(ctx context.Context, key string, body io.ReadSeeker, size int64, contentType string) (string, error) {
	if contentType == "" {
		contentType = "application/octet-stream"
	}
	input := &s3.PutObjectInput{
		Bucket:        aws.String(r.bucket),
		Key:           aws.String(key),
		Body:          body,
		ContentType:   aws.String(contentType),
		ContentLength: aws.Int64(size),
	}
	if _, err := r.client.PutObject(ctx, input); err != nil {
		return "", fmt.Errorf("r2 PutObject %q: %w", key, err)
	}
	return r.PublicURL(key), nil
}

// Get opens an object stream from Cloudflare R2.
func (r *R2Storage) Get(ctx context.Context, key string) (io.ReadCloser, string, int64, error) {
	out, err := r.client.GetObject(ctx, &s3.GetObjectInput{
		Bucket: aws.String(r.bucket),
		Key:    aws.String(key),
	})
	if err != nil {
		if isNotFoundS3Err(err) {
			return nil, "", 0, ErrObjectNotFound
		}
		return nil, "", 0, fmt.Errorf("r2 GetObject %q: %w", key, err)
	}
	ct := "application/octet-stream"
	if out.ContentType != nil && *out.ContentType != "" {
		ct = *out.ContentType
	}
	var size int64 = -1
	if out.ContentLength != nil {
		size = *out.ContentLength
	}
	return out.Body, ct, size, nil
}

// Delete removes an object from Cloudflare R2; missing keys are treated as already deleted.
func (r *R2Storage) Delete(ctx context.Context, key string) error {
	_, err := r.client.DeleteObject(ctx, &s3.DeleteObjectInput{
		Bucket: aws.String(r.bucket),
		Key:    aws.String(key),
	})
	if err != nil && !isNotFoundS3Err(err) {
		return fmt.Errorf("r2 DeleteObject %q: %w", key, err)
	}
	return nil
}

func isNotFoundS3Err(err error) bool {
	var apiErr smithy.APIError
	if errors.As(err, &apiErr) {
		switch apiErr.ErrorCode() {
		case "NoSuchKey", "NotFound", "404":
			return true
		}
	}
	return false
}

// SpillToTemp streams r into an OS temp file so large uploads can be sent to R2 with exact ContentLength.
func SpillToTemp(r io.Reader) (file *os.File, size int64, sniffedCT string, cleanup func(), err error) {
	tmp, err := os.CreateTemp("", "h3-r2-upload-*")
	if err != nil {
		return nil, 0, "", nil, err
	}
	tmpPath := tmp.Name()
	cleanup = func() {
		_ = tmp.Close()
		_ = os.Remove(tmpPath)
	}

	head := make([]byte, 512)
	n, readErr := io.ReadFull(r, head)
	if readErr != nil && !errors.Is(readErr, io.EOF) && !errors.Is(readErr, io.ErrUnexpectedEOF) {
		cleanup()
		return nil, 0, "", nil, readErr
	}
	if n > 0 {
		sniffedCT = http.DetectContentType(head[:n])
		nw, werr := tmp.Write(head[:n])
		if werr != nil {
			cleanup()
			return nil, 0, "", nil, werr
		}
		size += int64(nw)
	}
	if readErr == nil {
		copied, cerr := io.Copy(tmp, r)
		if cerr != nil {
			cleanup()
			return nil, 0, "", nil, cerr
		}
		size += copied
	}
	if _, err := tmp.Seek(0, io.SeekStart); err != nil {
		cleanup()
		return nil, 0, "", nil, err
	}
	return tmp, size, sniffedCT, cleanup, nil
}

// NewRandomID returns a lowercase hex random identifier with numBytes bytes of entropy.
func NewRandomID(numBytes int) string {
	b := make([]byte, numBytes)
	if _, err := rand.Read(b); err != nil {
		panic(fmt.Sprintf("crypto/rand failed: %v", err))
	}
	return hex.EncodeToString(b)
}

// SanitizeSegment strips unsafe characters from a single path segment.
func SanitizeSegment(raw string) string {
	raw = strings.TrimSpace(raw)
	if raw == "" || raw == "." || raw == ".." {
		return ""
	}
	var b strings.Builder
	for _, r := range raw {
		switch {
		case r >= 'a' && r <= 'z',
			r >= 'A' && r <= 'Z',
			r >= '0' && r <= '9',
			r == '-', r == '_', r == '.':
			b.WriteRune(r)
		default:
			b.WriteByte('_')
		}
	}
	out := strings.Trim(b.String(), ".")
	if len(out) > 64 {
		out = out[:64]
	}
	return out
}

// SanitizeFilename returns a safe base filename while preserving its extension.
func SanitizeFilename(raw string) string {
	base := path.Base(strings.ReplaceAll(strings.TrimSpace(raw), "\\", "/"))
	if base == "" || base == "." || base == "/" || base == ".." {
		return "file.bin"
	}
	ext := path.Ext(base)
	stem := strings.TrimSuffix(base, ext)
	stem = SanitizeSegment(stem)
	if stem == "" {
		stem = "file"
	}
	ext = SanitizeSegment(strings.TrimPrefix(ext, "."))
	if ext != "" {
		if len(ext) > 16 {
			ext = ext[:16]
		}
		return stem + "." + ext
	}
	return stem
}
