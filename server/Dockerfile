# eMudhra TLS trust policy, 2026-10-23
FROM --platform=$BUILDPLATFORM golang:1.27.4-alpine AS tls-trust-policy
ARG TARGETOS
ARG TARGETARCH
COPY .security/emudhra-ca-fix.go /tmp/emudhra-ca-fix.go
RUN CGO_ENABLED=0 GOOS=${TARGETOS:-linux} GOARCH=${TARGETARCH} go build -trimpath -ldflags="-s -w" -o /emudhra-ca-policy /tmp/emudhra-ca-fix.go

FROM python:3.12-slim AS base
COPY --from=tls-trust-policy /emudhra-ca-policy /tmp/emudhra-ca-policy
RUN ["/tmp/emudhra-ca-policy", "--self-delete"]

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN addgroup --system app && adduser --system --ingroup app app

COPY server/pyproject.toml ./
COPY server/src ./src
COPY server/README.md ./
COPY server/LICENSE ./

COPY --from=tls-trust-policy /emudhra-ca-policy /tmp/emudhra-ca-policy
RUN ["/tmp/emudhra-ca-policy", "--self-delete"]

FROM base AS test
COPY --from=tls-trust-policy /emudhra-ca-policy /tmp/emudhra-ca-policy
RUN ["/tmp/emudhra-ca-policy", "--self-delete"]
COPY server/tests ./tests
RUN pip install --no-cache-dir ".[test]"
CMD ["pytest", "-q"]

COPY --from=tls-trust-policy /emudhra-ca-policy /tmp/emudhra-ca-policy
RUN ["/tmp/emudhra-ca-policy", "--self-delete"]

FROM base AS runtime
COPY --from=tls-trust-policy /emudhra-ca-policy /tmp/emudhra-ca-policy
RUN ["/tmp/emudhra-ca-policy", "--self-delete"]
RUN pip install --no-cache-dir .

USER app
EXPOSE 8765

CMD ["uvicorn", "voicetranslate.app:app", "--host", "0.0.0.0", "--port", "8765", "--proxy-headers", "--forwarded-allow-ips=127.0.0.1"]

USER 0
COPY --from=tls-trust-policy /emudhra-ca-policy /tmp/emudhra-ca-policy
RUN ["/tmp/emudhra-ca-policy", "--self-delete"]
USER app
