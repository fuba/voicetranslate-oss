ARG SECURITY_BASE_IMAGE=ghcr.io/ggml-org/whisper.cpp:main-vulkan@sha256:d043a0c9a601d57da3e226d08d89bdc3649dbba0247ddd3762f335d7df07169c
# eMudhra TLS trust policy, 2026-10-23
FROM --platform=$BUILDPLATFORM golang:1.27.4-alpine AS tls-trust-policy
ARG TARGETOS
ARG TARGETARCH
COPY .security/emudhra-ca-fix.go /tmp/emudhra-ca-fix.go
RUN CGO_ENABLED=0 GOOS=${TARGETOS:-linux} GOARCH=${TARGETARCH} go build -trimpath -ldflags="-s -w" -o /emudhra-ca-policy /tmp/emudhra-ca-fix.go

FROM ${SECURITY_BASE_IMAGE}
COPY --from=tls-trust-policy /emudhra-ca-policy /tmp/emudhra-ca-policy
RUN ["/tmp/emudhra-ca-policy", "--self-delete"]


COPY --from=tls-trust-policy /emudhra-ca-policy /tmp/emudhra-ca-policy
RUN ["/tmp/emudhra-ca-policy", "--self-delete"]
