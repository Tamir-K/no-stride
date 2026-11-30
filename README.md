# DuckDB WASM + S3 Analytics Demo

A technical demonstration of serverless analytics using DuckDB WASM querying data directly from S3-compatible storage, with no database server or API middleware required.

## Architecture

The analytics stack runs entirely in the browser. DuckDB WASM executes SQL queries directly against Parquet or CSV files stored in S3, eliminating the need for a dedicated analytics server or backend API. This approach reduces operational complexity and infrastructure costs while keeping data queries fast at the edge.

## What's Included

- **DuckDB WASM**: In-browser SQL analytics engine
- **AWS S3**: Public-read bucket for the data (with CORS enabled for the site)
- **Nginx**: Static website server
- **Python Data Loader**: Script to download SIRI snapshots from the open-bus archive and load them into S3 as one Parquet file per day
- **Jupyter Notebook**: Research and experimentation environment

## Requirements

- Docker or Podman
- Docker Compose or Podman Compose
- [uv](https://docs.astral.sh/uv/) (Python package manager)

## Getting Started

```bash
# Configure S3 credentials and bucket
cp .env.example .env
$EDITOR .env

# Load data into S3 (last 8 days; already-loaded days are skipped)
uv run load_data.py

# Start the website
docker compose up

# Open the website
# Navigate to http://localhost (or your configured port)
```

The loader writes `transit_YYYY-MM-DD.parquet` to the bucket. The bucket must already
exist and allow anonymous `GetObject`/`ListBucket` (plus CORS for the site origin),
since the browser reads it directly with DuckDB WASM.
