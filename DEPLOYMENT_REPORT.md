# XLytics V2 Deployment Report

**Repository:** https://github.com/soubhagyadixit41-ops/Xlyitics.git  
**Application entry point:** `app.main:app`  
**Published commit:** `e3aef7c93ea97f59a86be49afad7c4004761bdf5`  
**Release status:** GitHub publication verified; Render deployment requires the account owner to complete provider authorization and production secret entry.

## Published scope

The V2 publishing workspace contains the `app/`, `analytics/`, `alembic/`, `demo_datasets/`, `static/`, `templates/`, `tests/`, CI workflow, Docker configuration, Render blueprint, and deployment documentation. The legacy root `app.py`, local environment files, uploads, generated reports, virtual environments, and private credentials are excluded.

## Local validation

- Python compilation: passed.
- JavaScript syntax check: passed.
- Phase 7 UI tests: 4 passed.
- Docker image build: passed.
- Compose configuration: passed.
- Container import smoke test: passed.
- Container user check: passed as UID `10001`.
- GitHub `main` ref: verified at the published commit above.

## Render handoff

`render.yaml` is configured for `app.main:app`, Python `3.11.11`, private Supabase Storage, and explicit production environment variables. Values marked `sync: false` must be entered in the Render dashboard without committing them. Before first production deploy, run `alembic upgrade head` against the intended production database and verify `/health` and `/api/health`.

Render deployment is not claimed here until the repository is connected to a Render account, production variables are entered, the service deploys, and its health endpoint is observed.

## Security boundary

No credentials, `.env` files, user uploads, production data, or deployment tokens are included in the publication workspace. No force push, database reset, Redis flush, or destructive storage operation is part of this release.
