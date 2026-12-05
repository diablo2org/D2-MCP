# The hosted server: D2-MCP over HTTP. Built from the repository root:
#   flyctl deploy --config deploy/fly/fly.toml --dockerfile deploy/fly/Dockerfile .
# Data lives on a volume at /data (see README.md here); nothing from the game is in the image.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml README.md ./
COPY d2mcp ./d2mcp
RUN pip install --no-cache-dir .
ENV D2MCP_DATA_DIR=/data DECOMP_DIR=/data/decomp PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["d2-mcp", "--http", "--host", "0.0.0.0", "--port", "8000"]
