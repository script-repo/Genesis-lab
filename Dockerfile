FROM python:3.12-slim
WORKDIR /lab
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_NO_DEV=1 PATH=/lab/.venv/bin:$PATH
RUN --mount=type=secret,id=ca,target=/etc/ssl/certs/ca-certificates.crt pip install --cert /etc/ssl/certs/ca-certificates.crt --no-cache-dir uv==0.13.9
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=ca,target=/etc/ssl/certs/ca-certificates.crt SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt uv sync --frozen --no-dev --no-install-project
COPY --chown=65532:65532 genesis genesis
COPY --chown=65532:65532 ui ui
USER 65532:65532
CMD ["uvicorn","genesis.web:app","--host","127.0.0.1","--port","8080","--no-proxy-headers"]
