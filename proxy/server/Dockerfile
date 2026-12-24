# Build from proxy/ directory:
#   docker build -f server/Dockerfile -t minimax-h3-proxy-server .

FROM golang:1.27-alpine AS builder
WORKDIR /src

COPY go.mod go.sum ./
RUN go mod download

COPY internal/ ./internal/
COPY server/ ./server/
RUN CGO_ENABLED=0 GOOS=linux go build -ldflags="-s -w" -o app ./server

FROM alpine:3.20
WORKDIR /app

RUN apk add --no-cache ca-certificates tzdata && mkdir -p /data

COPY --from=builder /src/app ./app

ENV PROXY_LISTEN_ADDR=:8090
ENV PROXY_DB_PATH=/data/proxy.db

EXPOSE 8090

CMD ["./app"]
