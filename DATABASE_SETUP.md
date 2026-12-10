# XLytics V2 – PostgreSQL & Alembic Database Setup Guide

This guide covers setting up PostgreSQL locally or on **Supabase (Free Tier)** for XLytics V2 using **SQLAlchemy 2.0**, **psycopg 3**, and **Alembic**.

---

## 1. Install PostgreSQL Locally

### Windows
1. Download the PostgreSQL installer (version 15 or 16 recommended) from [postgresql.org/download/windows](https://www.postgresql.org/download/windows/).
2. Run the installer, set a password for the `postgres` superuser, and keep the default port `5432`.
3. Verify installation in PowerShell:
   ```powershell
   psql --version
   ```

### macOS (Homebrew)
```bash
brew install postgresql@16
brew services start postgresql@16
```

### Linux (Ubuntu/Debian)
```bash
sudo apt update && sudo apt install -y postgresql postgresql-contrib
sudo systemctl enable --now postgresql
```

---

## 2. Initialize the Local Database

Create a dedicated database and user for XLytics:

```sql
CREATE USER xlytics_user WITH PASSWORD 'your_strong_password';
CREATE DATABASE xlytics OWNER xlytics_user;
GRANT ALL PRIVILEGES ON DATABASE xlytics TO xlytics_user;
```

Or using the default `postgres` user:
```powershell
psql -U postgres -c "CREATE DATABASE xlytics;"
```

---

## 3. Configure `DATABASE_URL`

Add `DATABASE_URL` to your local `.env` file (never commit `.env` to Git):

```env
DATABASE_URL=postgresql+psycopg://username:password@localhost:5432/xlytics
DB_POOL_SIZE=5
DB_MAX_OVERFLOW=5
DB_POOL_TIMEOUT=30
DB_POOL_RECYCLE=1800
```

> **Note:** `app/core/config.py` automatically normalizes `postgres://` and `postgresql://` URLs to `postgresql+psycopg://` for psycopg 3 compatibility.

---

## 4. Run Alembic Migrations

Alembic is the single source of truth for schema changes (`alembic/versions/0001_initial_schema.py`).

### Apply all migrations
```powershell
alembic upgrade head
```

### Check current migration status
```powershell
alembic current
alembic history
```

### Preview SQL without executing (Offline mode)
```powershell
alembic upgrade head --sql
```

### Roll back the last migration
```powershell
alembic downgrade -1
```

### Generate a new migration after editing ORM models
```powershell
alembic revision --autogenerate -m "describe_change"
```

---

## 5. Inspect Database Tables

Connect with `psql`:
```powershell
psql -U username -d xlytics -h localhost
```

Useful inspection commands inside `psql`:
```sql
\dt                          -- List all tables (users, datasets, dataset_profiles, chat_messages)
\d datasets                  -- Inspect columns, types, and indexes for datasets
\d dataset_profiles          -- Inspect JSONB columns and foreign keys
SELECT id, original_filename, rows_count, status, created_at FROM datasets;
```

---

## 6. Connect to Supabase PostgreSQL (Free Tier)

1. Create a free project at [supabase.com](https://supabase.com).
2. Go to **Project Settings → Database → Connection string**.
3. **Recommended for Render / Persistent Web Services (Session Pooler or Direct)**:
   ```env
   DATABASE_URL=postgresql+psycopg://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require
   ```
4. **Free-Tier Connection & Pooling Guidelines**:
   - Keep `DB_POOL_SIZE=5` and `DB_MAX_OVERFLOW=5` (total max 10 connections per worker) to stay safely within Supabase Free Tier connection limits.
   - `pool_pre_ping=True` and `DB_POOL_RECYCLE=1800` are enabled by default in `app/db/session.py` to recover cleanly from free-tier idle connection drops.
   - If using Supabase **Transaction Pooler (port `6543`)**, prepared statements should be disabled if encountered; **Session mode (port `5432`)** is recommended for SQLAlchemy + Alembic migrations.
   - Run `alembic upgrade head` against your Supabase `DATABASE_URL` before deploying.

---

## 7. Run Database Tests

Run the full automated test suite:
```powershell
python -m unittest discover -s tests -v
```

To run the Phase 2 integration tests directly against a **dedicated PostgreSQL test database** (testing live PostgreSQL `JSONB`, `UUID`, constraints, and Alembic `upgrade`/`downgrade`):
```powershell
$env:TEST_DATABASE_URL="postgresql+psycopg://username:password@localhost:5432/xlytics_test"
python -m unittest tests/test_v2_phase2_db.py -v
```

> **Warning:** Never point `TEST_DATABASE_URL` at a production database—the test suite drops and recreates tables on every test case.

---

## 8. Reset a Local Development Database Safely

To reset only your local development database:
```powershell
alembic downgrade base
alembic upgrade head
```

Or drop and recreate the local database:
```powershell
psql -U postgres -c "DROP DATABASE IF EXISTS xlytics;"
psql -U postgres -c "CREATE DATABASE xlytics;"
alembic upgrade head
```
