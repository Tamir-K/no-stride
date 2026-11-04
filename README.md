# DuckDB WASM + S3 Analytics Demo

A technical demonstration of serverless analytics using DuckDB WASM querying data directly from S3-compatible storage, with no database server or API middleware required.

## Architecture

The analytics stack runs entirely in the browser. DuckDB WASM executes SQL queries directly against Parquet or CSV files stored in S3, eliminating the need for a dedicated analytics server or backend API. This approach reduces operational complexity and infrastructure costs while keeping data queries fast at the edge.

## What's Included

- **DuckDB WASM**: In-browser SQL analytics engine
- **MinIO**: Local S3-compatible object storage (containerized)
- **Nginx**: Static website server
- **Python Data Loader**: Script to populate MinIO with sample data
- **Jupyter Notebook**: Research and experimentation environment

## Requirements

- Docker or Podman
- Docker Compose or Podman Compose
- [uv](https://docs.astral.sh/uv/) (Python package manager)

## Getting Started

```bash
# Start services
docker compose up

# Load data into MinIO
uv run load_data.py

# Open the website
# Navigate to http://localhost (or your configured port)
```