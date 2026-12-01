# --- UI --------------------------------------------------------------------------------------
FROM oven/bun:1 AS ui
WORKDIR /ui
COPY frontend/package.json frontend/bun.lock* ./
RUN bun install
COPY frontend/ ./
RUN bun run build

# --- API + static UI -------------------------------------------------------------------------
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY backend/pyproject.toml ./
COPY backend/app ./app
RUN pip install --no-cache-dir .
COPY --from=ui /ui/dist /app/static
RUN mkdir /data && chown 1000:1000 /data
ENV STATIC_DIR=/app/static DATABASE_URL=sqlite:////data/dns-manager.db
VOLUME /data
USER 1000:1000
EXPOSE 8000
# Behind a reverse proxy / ingress set FORWARDED_ALLOW_IPS so the DynDNS endpoint sees client addresses.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
