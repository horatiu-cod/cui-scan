# ---------- Multi‑stage Docker build for CUI‑Scan ----------
# Builder stage: create a virtual environment and install dependencies
FROM python:3.12-slim AS builder
WORKDIR /app
# Install build tools (uv) and curl for health check
RUN pip install --no-cache-dir uv==0.2.0
# Copy the project files
COPY . .
# Install runtime dependencies (including dev deps for optional testing)
RUN uv sync --no-dev

# Runtime stage: lightweight image with only what's needed
FROM python:3.12-slim AS runtime
WORKDIR /app
# Copy only the installed packages and source code from builder
COPY --from=builder /app/.venv /app/.venv
COPY src ./src
COPY pyproject.toml .
# Expose the FastAPI default port
EXPOSE 8000
# Set environment variables for the virtual‑env location and optionally proxy settings
ENV VIRTUAL_ENV=/app/.venv
ENV PATH="$VIRTUAL_ENV/bin:$PATH"
# Optional: honor HTTP/HTTPS proxy variables if they are present at container start
#ENV HTTP_PROXY=${HTTP_PROXY}
#ENV HTTPS_PROXY=${HTTPS_PROXY}
# Launch the application
CMD ["uvicorn", "src.cui_scan.web.app:app", "--host", "[IP_ADDRESS]", "--port", "8000"]
