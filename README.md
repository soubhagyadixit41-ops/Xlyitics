# XLYTICS

Your data. Clearer decisions. XLYTICS transforms Excel (.xlsx, .xls) and CSV files into interactive dashboards, statistical profiles, visual charts, PDF/JSON reports, and grounded dataset chat. The application supports **Groq Cloud API** for hosted inference and local **Ollama** for offline development.

## Project Overview

This project showcases full-stack engineering with a FastAPI backend, Pandas analytics, Plotly charts, Jinja2 templates, storage-aware datasets, and a dynamic LLM provider abstraction. The UI is a responsive dark-first workspace with glass surfaces, focused hierarchy, and subtle motion.

---

## Features

- **File Upload Engine**: Robust parser for CSV, XLSX, and XLS datasets with Pandas format verification.
- **Built-in Demo Datasets**: Instant access to Retail, Agriculture, and Customer Spend mock profiles without uploading files.
- **Quality & Profile Summarizer**: Overview metrics (records, dimensions, duplications), columns schema, and data types mapping.
- **Descriptive Statistics & Anomaly Detection**: Complete statistics (means, medians, standard deviations, range, IQR) coupled with IQR anomaly outlier scanners.
- **Auto-Generated Interactive Charts**: Auto-rendered Plotly visualizations (Time-Series, Distributions, Category Frequencies, Correlation Heatmaps, Outliers Scatter Plots).
- **AI-Powered Analytics Insights**: Automated insights on data quality warning, correlation pairs, trends, and category dominance.
- **LLM Dataset Chat**: Grounded, analytical conversation based on compact dataset profiles, using Groq Cloud API as primary or Ollama locally.
- **Export Formats**: Professional print-optimized PDF generation and raw metadata exports to JSON.

---

## Architecture Diagram

```mermaid
flowchart TD
    A["CSV / Excel Upload or Demo Dataset"] --> B["FastAPI Backend"]
    B --> C["Pandas DataFrame Loader"]
    C --> D["Summary + Quality + Statistics"]
    C --> E["Plotly Chart Generator"]
    C --> F["Insight Engine"]
    D --> G["Cached Dataset Context"]
    F --> G
    G --> H{"LLM Provider Router"}
    H -- "GROQ_API_KEY Configured" --> I["Groq API (Cloud)"]
    H -- "GROQ_API_KEY Absent" --> J["Ollama API (Local Fallback)"]
    I --> K["Groq hosted assistant"]
    J --> L["Llama 3.2 Assistant"]
    D --> M["Dashboard UI"]
    E --> M
    F --> M
    K --> M
    L --> M
    M --> N["PDF / JSON Export"]
```

---

## Tech Stack

- **Backend**: FastAPI, Uvicorn
- **Data & Visualization**: Pandas, NumPy, Plotly, OpenPyXL
- **Templating**: Jinja2 (HTML5 / CSS3 / JavaScript ES6)
- **AI Integrations**: Groq API (Cloud), Ollama API (Local Development)
- **Models**: Groq production model configured by `GROQ_MODEL`, Llama 3.2 (Local Ollama fallback)

---

## Environment Variables

The application reads variables from system environment variables, falling back to a local `.env` file for development.

| Variable Name | Purpose | Default / Example |
| :--- | :--- | :--- |
| `GROQ_API_KEY` | Authentication key for Groq Cloud. If set, Groq is used. | `gsk_...` |
| `GROQ_MODEL` | The model name used on the Groq API. | `openai/gpt-oss-120b` |
| `OLLAMA_URL` | Local Ollama endpoint url (for fallback). | `http://localhost:11434` |
| `OLLAMA_MODEL` | Local Ollama model name (for fallback). | `llama3.2` |
| `DATABASE_URL` | PostgreSQL connection URL (local or Supabase). | `postgresql+psycopg://...` |
| `JWT_SECRET_KEY` | Signing key for JWT access/refresh tokens (`python -c "import secrets; print(secrets.token_urlsafe(48))"`). | *(required secret)* |
| `JWT_ALGORITHM` | JWT signing algorithm. | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Short-lived access token lifetime (minutes). | `15` |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Refresh token lifetime (days). | `7` |
| `COOKIE_SECURE` | Set `true` in HTTPS production environments. | `false` |
| `STORAGE_BACKEND` | Dataset storage backend: `local` for development or `supabase` for persistent storage. | `local` |
| `SUPABASE_URL` | Supabase project URL used only by the backend storage service. | `https://<project>.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | Backend-only Supabase service-role key. Never expose it to the browser. | *(required for Supabase storage)* |
| `SUPABASE_STORAGE_BUCKET` | Private Storage bucket for dataset objects. | `xlytics-datasets` |
| `STORAGE_TIMEOUT_SECONDS` | Supabase Storage request timeout. | `15` |

---

## Installation & Local Development

### 1. Set Up Python Environment
Clone the repository and install dependencies in a virtual environment:
```powershell
python -m venv venv
# On Windows:
venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure Local Settings
Create a `.env` file in the root folder (see `.env.example` and [`DATABASE_SETUP.md`](DATABASE_SETUP.md) for PostgreSQL & Alembic setup):
```env
# Production cloud (highly recommended)
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=openai/gpt-oss-120b

# Local Ollama Fallback (if Groq key is unset)
OLLAMA_URL=http://localhost:11434
OLLAMA_MODEL=llama3.2

# Persistent dataset storage (production)
STORAGE_BACKEND=supabase
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your_backend_only_service_role_key
SUPABASE_STORAGE_BUCKET=xlytics-datasets
```

For local development, keep `STORAGE_BACKEND=local`. For Supabase Storage, create a private bucket named `xlytics-datasets` in the Supabase Dashboard, then run the Alembic migration before starting the application:

```powershell
alembic upgrade head
```

The service-role key belongs only in the server environment. Dataset objects use ownership-scoped paths such as `users/{user_id}/datasets/{dataset_id}/{filename}` and are never exposed as public URLs.

### 3. Optional: Configure Local Ollama Fallback
If you are developing locally without a Groq API key:
- Install Ollama from [https://ollama.com](https://ollama.com).
- Open terminal and run:
  ```powershell
  ollama pull llama3.2
  ollama serve
  ```

### 4. Run the Server
Start the development server:
```powershell
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser.

---

## Verification & Tests

Run the unit and integration test scripts to verify the configuration and analytics profiling engine before pushing code:
```powershell
# Run LLM provider unit tests
python "C:\Users\soubhagy\.gemini\antigravity\brain\571e0073-3827-42d2-84b2-a6ad9806edbb\scratch\verify_llm.py"

# Run analytics pipeline integration tests
python verify_analytics.py
```

### CI and Docker

Ubuntu CI is defined in `.github/workflows/ci.yml`. It runs compilation, storage tests, the Linux ASGI smoke test, the opt-in live Supabase ASGI test, and analytics verification. Live Supabase endpoint tests require `XLytics_LIVE_SUPABASE_TESTS=1` and explicitly configured secrets; ordinary CI does not use personal credentials.

Build the local API image with `docker build -t xlytics-api .`. The image excludes `.env` and runs as a non-root user. Redis is optional for normal API operation; use the worker service only when Redis is available.

Dataset deletion commits database metadata before attempting storage cleanup. A failed storage cleanup is logged and can be retried without restoring a dangling dataset record.

---

## API Endpoints

- **`GET /health`**: Dynamic service health status. Returns `{"status": "ok", "provider": "...", "version": "1.0.0"}` for Render checkers.
- **`GET /`**: Home page with dataset upload portal and demo selector.
- **`POST /upload`**: Process and save uploaded CSV or Excel files.
- **`GET /dashboard?file_id=<uuid>`**: Interactive analytics dashboard.
- **`GET /api/summary/{file_id}`**: Schema overview and features info.
- **`GET /api/quality/{file_id}`**: Descriptives, health score, warnings, and outliers.
- **`GET /api/charts/{file_id}`**: Plotly JSON specifications.
- **`GET /api/insights/{file_id}`**: Plain-text statistical findings.
- **`GET /api/ai-provider`**: Active LLM provider configuration.
- **`POST /api/chat`**: Dataset chatbot query handler.
- **`GET /api/download-export/{file_id}`**: Profile export as JSON.

---

## Render Deployment Guide

### Storage and Deployment Notes
> [!WARNING]
> Render web filesystems are ephemeral. Production uploads must use the configured private Supabase Storage backend; local `uploads/` is for development and Docker Compose only. The private bucket is `xlytics-datasets`, and objects are ownership-scoped.

### Option A: Blueprint 1-Click Deployment (Recommended)
This repository includes a `render.yaml` file that pre-configures everything.
1. Commit all files and push to your GitHub repository.
2. In your Render Dashboard, click **New** -> **Blueprint**.
3. Link your repository.
4. Set the required production environment variables in the prompts, including PostgreSQL, Redis, JWT, Supabase Storage, CORS, and `GROQ_API_KEY` values.
5. Click **Approve**. Render will automatically provision, build, and deploy the service.

### Option B: Manual Web Service Deployment
1. Click **New** -> **Web Service** in Render.
2. Connect your GitHub repository.
3. Select Environment as **Python**.
4. Configure commands:
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
5. In **Environment Variables**, set the `sync: false` entries from `render.yaml`: `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET_KEY`, `ALLOWED_ORIGINS`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and `GROQ_API_KEY`. Keep the Supabase bucket private and use `GROQ_MODEL=openai/gpt-oss-120b` (or another model enabled for your Groq account).
6. Apply Alembic migrations safely before serving production traffic: `alembic upgrade head` using the production `DATABASE_URL`. Do not run destructive resets.
6. Click **Deploy Web Service**.

---

## Production Deployment Checklist

- [x] Create Blueprint (`render.yaml`) and Heroku-compatible `Procfile`.
- [x] Configure production logging (no leaks of API keys, prompts, or dataset content).
- [x] Implement dynamic startup folder creations (`uploads/`, `temp/`, `generated_reports/`).
- [x] Add dynamic `/health` endpoint for Render uptime monitoring.
- [x] Configure environment fallbacks (prevent local `.env` overwriting Render config).
- [x] Remove any hardcoded localhost assumptions from frontend and backend.
- [x] Verify urllib API requests include custom User-Agent to bypass Cloudflare Error 1010.
- [x] Validate all pipeline and provider unit tests pass successfully.

---

## Screenshots

The current V2 UI is a dark-first responsive workspace with an XLYTICS landing flow, demo dataset selector, KPI dashboard, Plotly visualizations, quality signals, and grounded dataset chat. Repository screenshots are intentionally deferred until the Linux browser capture pass can run; placeholder images are not used as product evidence.

---

## Phase 4: Redis Caching, Rate Limiting & Background Jobs

- **Redis Configuration**: Set `REDIS_URL=redis://localhost:6379/0` locally (via `docker-compose.yml`) or `REDIS_URL=rediss://default:<password>@<endpoint>.upstash.io:6379` for Upstash Redis Free Tier.
- **Cache Key & TTL Strategy**:
  - Private analytics: `xlytics:analytics:user:{owner_id}:dataset:{dataset_id}:{operation}` (`900s` default, `1800s` charts).
  - Public demo analytics: `xlytics:analytics:public_demo:dataset:{dataset_id}:{operation}` (`3600s`).
  - Explicitly invalidated via `SCAN`/`DEL` on dataset deletion, job recalculation, or `?recalculate=true`.
- **Distributed Rate Limiting**: Atomic Redis Lua sliding-window limiter with `Retry-After` headers and automatic in-memory fallback if Redis is unavailable.
- **Observability**: `GET /health` reports `database` and `redis` independently; `GET /api/metrics` exposes cache hits/misses/ratio/latencies and rate-limit rejections.
- **Background Jobs & Local Worker**:
  - Run local worker: `python -m app.jobs.worker` (or `docker compose up --build`).
  - Free-tier Render web services without a separate worker automatically fall back to FastAPI `BackgroundTasks` in-process execution.
