# MiniMax-H3 Studio Reverse-Poll Proxy

A Go public queue server (`proxy/server`) and local GPU worker CLI (`proxy/cmd`) that expose an internal MiniMax-H3 Studio instance over the public internet without opening inbound ports on the GPU machine.

## Directory Structure

```text
proxy/
├── go.mod
├── .env.example
├── internal/
│   └── protocol/           # Shared worker/server DTOs
├── cmd/                    # Local GPU polling CLI worker
└── server/                 # Public HTTP server (Gorilla Mux + SQLite + R2)
    ├── config/             # Environment + .env loader (godotenv)
    ├── models/             # Pure data structs
    ├── dao/                # SQLite schema & entity DAOs (job, upload, worker)
    ├── storage/            # Cloudflare R2 object storage client
    ├── handlers/           # Route handlers & standard {success, data/message} responses
    ├── middleware/         # API key authentication middleware
    ├── Dockerfile          # Multi-stage alpine Docker build
    └── main.go             # Entrypoint (Mux, CORS, LoggingHandler, graceful shutdown)
```

## Response Convention

All JSON API endpoints (on both `proxy/server` and MiniMax-H3 Studio's Python API) return HTTP `200 OK` with a unified envelope:

- Success with payload: `{ "success": true, "data": ... }`
- Success with message: `{ "success": true, "message": "..." }`
- Failure: `{ "success": false, "message": "..." }`
- Pagination (`GET /api/jobs?page=1&page_size=20`): `{ "success": true, "data": { "list": [...], "total": 100, "page": 1, "page_size": 20 } }`
- Sole non-200 exception: HTTP `401 Unauthorized` from authentication middleware when API key / session auth fails.
- Unauthenticated liveness probe: `GET /health` returns HTTP `200 OK` with body `OK`.

## File Storage (Cloudflare R2)

- **Job input files** (`POST /api/jobs`, `POST /api/upscale`): uploaded to R2 under `<R2_KEY_PREFIX>/jobs/<job_id>/inputs/...` (default prefix: `studio-proxy`), bound to `job_id` in SQLite, and fetched by the CLI via the authenticated `GET /api/files/{id}` API.
- **Job output artifacts** (`POST /api/upload`): uploaded by the CLI with `job_id` and `direction=output`, stored under `<R2_KEY_PREFIX>/jobs/<job_id>/outputs/...`, and exposed via R2 public URLs.
- **Cascade deletion** (`DELETE /api/jobs/{id}`): deletes all bound R2 objects (both input files and generated outputs) before removing the SQLite records.
- **Automatic expiration cleanup**: a background goroutine runs once per day (`PROXY_CLEANUP_INTERVAL`, default `24h`) to delete finished jobs (`done`, `failed`, `canceled`) and their bound R2 objects once `PROXY_JOB_RETENTION` (default `24h`) has elapsed after completion.

## Build & Docker

Local binaries:

```bash
cd proxy
go build -o bin/proxy-server ./server
go build -o bin/proxy-cli ./cmd
```

Docker image for the public server (run from `proxy/`):

```bash
cd proxy
docker build -f server/Dockerfile -t minimax-h3-proxy-server .

docker run -d --name minimax-h3-proxy-server \
  -p 8090:8090 \
  -v $(pwd)/data:/data \
  --env-file .env \
  -e PROXY_API_KEY="my-secret-key" \
  -e PROXY_DB_PATH="/data/proxy.db" \
  minimax-h3-proxy-server
```

## Configuration

See [`.env.example`](.env.example).

### Server Environment Variables

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `PROXY_API_KEY` | Yes | — | Shared API key required for all `/api/*` requests (`Authorization: Bearer` or `X-API-Key`) |
| `PROXY_DB_PATH` | No | `./proxy.db` | SQLite database file path |
| `PROXY_LISTEN_ADDR` | No | `:8090` | HTTP listen address |
| `CORS_ORIGINS` | No | `localhost:4321,3000,8080` | Comma-separated allowed CORS origins |
| `R2_ENDPOINT` | Yes | — | Cloudflare R2 S3 endpoint (`https://<ACCOUNT_ID>.r2.cloudflarestorage.com`) |
| `R2_ACCESS_KEY_ID` | Yes | — | Cloudflare R2 access key ID |
| `R2_SECRET_ACCESS_KEY` | Yes | — | Cloudflare R2 secret access key |
| `R2_BUCKET` | Yes | — | Cloudflare R2 bucket name |
| `R2_PUBLIC_BASE_URL` | Yes | — | Public base URL for served R2 objects |
| `R2_KEY_PREFIX` | No | `studio-proxy` | Object key prefix inside the R2 bucket |
| `PROXY_MAX_UPLOAD_MB` | No | `512` | Maximum multipart request size in MB |
| `PROXY_LEASE_TTL` | No | `120s` | Worker job lease duration before automatic re-queue |
| `PROXY_WORKER_ONLINE_TTL` | No | `60s` | Window to consider a worker online in `/api/health` |
| `PROXY_JOB_RETENTION` | No | `24h` | Retention window after a job finishes before automatic deletion of job + R2 files (`0` disables cleanup) |
| `PROXY_CLEANUP_INTERVAL` | No | `24h` | How often the background cleanup goroutine sweeps expired finished jobs |

### CLI Flags / Environment Variables

| Flag | Env Var | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `--studio-url` | `STUDIO_URL` | Yes | — | MiniMax-H3 Studio base URL (e.g. `http://127.0.0.1:8190`) |
| `--studio-password` | `STUDIO_PASSWORD` | No | — | Optional Studio password if Studio auth is enabled |
| `--server-url` | `PROXY_SERVER_URL` | Yes | — | Public proxy server base URL |
| `--api-key` | `PROXY_API_KEY` | Yes | — | Proxy server API key |
| `--worker-id` | `PROXY_WORKER_ID` | No | `<host>-<pid>` | Worker identifier |
| `--poll-interval` | `PROXY_POLL_INTERVAL` | No | `2s` | Idle queue poll interval |
| `--studio-poll-interval` | `STUDIO_POLL_INTERVAL` | No | `2s` | Studio job polling interval |
| `--heartbeat-interval` | `PROXY_HEARTBEAT_INTERVAL` | No | `15s` | Job lease heartbeat interval |

## Tests

```bash
cd proxy
go test -v -race ./...
```
