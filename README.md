# CRM SaaS Backend

> multi-tenant CRM — 21 modules, FastAPI + PostgreSQL + Redis + MinIO

---

## Table of Contents

1. [Tech Stack](#tech-stack)
2. [Architecture](#architecture)
3. [Project Structure](#project-structure)
4. [Quick Start](#quick-start)
5. [Environment Variables](#environment-variables)
6. [Database](#database)
7. [Running Tests](#running-tests)
8. [API Documentation](#api-documentation)
9. [Modules](#modules)
10. [Security](#security)
11. [Background Jobs](#background-jobs)
12. [Deployment Commands](#deployment-commands)
13. [Credentials Reference](#credentials-reference)

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Framework | FastAPI 0.111 (async) |
| ORM | SQLAlchemy 2.0 (async) |
| Database | PostgreSQL 17 |
| Migrations | Alembic |
| Cache / Queue | Redis 7 |
| File Storage | MinIO (S3-compatible) |
| PDF Generation | Gotenberg 8 |
| Background Jobs | TaskIQ + Redis |
| Auth | JWT (PyJWT) — access + refresh tokens |
| 2FA | TOTP (pyotp) |
| Error Tracking | Sentry (optional) |
| Container | Docker + Docker Compose |

---

## Architecture

```
React Frontend
      │  HTTPS / WSS
      ▼
FastAPI Backend  ──────►  PostgreSQL (crm_db)
      │
      ├──► Redis (queue + rate-limit)
      ├──► MinIO (file storage)
      └──► Gotenberg (PDF generation)
```

**Key design decisions:**

- **Multi-tenancy**: Every table has `tenant_id`. Repository layer enforces it on every query — cross-tenant reads are architecturally impossible.
- **Soft deletes**: Records are never physically deleted. `is_deleted`, `deleted_at`, `deleted_by` on every table.
- **Audit logs**: Every CREATE / UPDATE / DELETE writes a before/after JSON snapshot to `audit_logs`.
- **Optimistic locking**: Every table has a `version` column. PUT requests require `expected_version`. Stale writes return `409 Conflict`.
- **Financial immutability**: Line items store price/name snapshots at creation time — future product price changes never alter past invoices.

---

## Project Structure

```
backend/
├── app/
│   ├── api/
│   │   ├── dependencies/     # Auth dependency (JWT decode + RBAC)
│   │   └── v1/               # All 21 module route files
│   ├── core/
│   │   ├── config.py         # Settings (pydantic-settings)
│   │   ├── security.py       # bcrypt hash/verify
│   │   ├── exceptions.py     # Global exception handlers
│   │   ├── responses.py      # ok() / paginated() envelope helpers
│   │   ├── redis_client.py   # Redis connection pool
│   │   ├── rate_limit.py     # SlowAPI limiter
│   │   └── telemetry.py      # OpenTelemetry setup
│   ├── db/
│   │   ├── base.py           # BaseModel / TenantBaseModel
│   │   ├── session.py        # Async engine + session factory
│   │   └── repository.py     # GenericRepository (tenant-isolated CRUD)
│   ├── models/               # 28 SQLAlchemy ORM models
│   ├── schemas/              # Pydantic v2 request/response schemas
│   ├── services/             # Business logic layer
│   ├── tasks/                # TaskIQ background jobs
│   └── main.py               # FastAPI app factory
├── alembic/
│   └── versions/             # 20 migration files (0001 → 0020)
├── tests/                    # 13 test files (flat structure)
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── pytest.ini
├── .env.example
└── alembic.ini
```

---

## Quick Start

### Prerequisites
- Docker Desktop installed and running
- Git

### 1. Clone and configure

```bash
git clone <repo-url>
cd backend

# Copy environment file and fill in secrets
cp .env.example .env
```

### 2. Start all services

```bash
docker compose up -d
```

This starts: PostgreSQL, Redis, MinIO, Gotenberg, and the FastAPI backend.

### 3. Apply migrations

```bash
docker exec crm_backend alembic upgrade head
```

### 4. Verify everything is running

```bash
# Health check
curl http://localhost:8000/healthz

# API docs
open http://localhost:8000/docs
```

---

## Environment Variables

Copy `.env.example` to `.env` and set these values:

| Variable | Description | Default |
|----------|-------------|---------|
| `SECRET_KEY` | JWT signing key — **change in production** | dev key |
| `POSTGRES_SERVER` | DB host | `db` (Docker service name) |
| `POSTGRES_USER` | DB username | `crm_user` |
| `POSTGRES_PASSWORD` | DB password | `crm_password` |
| `POSTGRES_DB` | DB name | `crm_db` |
| `REDIS_URL` | Redis connection string | `redis://redis:6379/0` |
| `MINIO_ENDPOINT` | MinIO host:port | `minio:9000` |
| `MINIO_ACCESS_KEY` | MinIO access key | `minioadmin` |
| `MINIO_SECRET_KEY` | MinIO secret key | `minioadmin` |

**Security note:** Generate a strong `SECRET_KEY` for production, e.g. `openssl rand -hex 32`. In production ensure `MINIO_SECURE=true` and MinIO is served over TLS.
| `GOTENBERG_URL` | Gotenberg PDF service URL | `http://gotenberg:3000` |
| `SMTP_HOST` | SMTP server | `smtp.gmail.com` |
| `SMTP_USER` | SMTP username | (empty) |
| `SMTP_PASSWORD` | SMTP password | (empty) |
| `SENTRY_DSN` | Sentry DSN for error tracking | (empty = disabled) |
| `OTEL_ENABLED` | Enable OpenTelemetry tracing | `false` |

---

## Database

### Production database: `crm_db`

```bash
# Run migrations
docker exec crm_backend alembic upgrade head

# Check current revision
docker exec crm_backend alembic current

# View migration history
docker exec crm_backend alembic history

# Create a new migration after model changes
docker exec crm_backend alembic revision --autogenerate -m "your description"
```

### Test database: `crm_db_test`

```bash
# Create test DB (one-time)
docker exec crm_postgres psql -U crm_user -d postgres -c "CREATE DATABASE crm_db_test OWNER crm_user;"

# Apply migrations to test DB
docker exec crm_backend sh -c "POSTGRES_DB=crm_db_test alembic upgrade head"
```

### Database access

```bash
# Connect to production DB
docker exec -it crm_postgres psql -U crm_user -d crm_db

# Connect to test DB
docker exec -it crm_postgres psql -U crm_user -d crm_db_test

# List all tables
\dt

# Quit
\q
```

---

## Running Tests

Tests run **inside the container** (all services accessible via Docker Compose internal network).

```bash
# Run ALL tests
docker exec crm_backend python -m pytest tests/ -v

# Run a specific test file
docker exec crm_backend python -m pytest tests/test_auth.py -v

# Run with coverage
docker exec crm_backend python -m pytest tests/ --cov=app --cov-report=term-missing

# Run only fast tests (no DB)
docker exec crm_backend python -m pytest tests/test_openapi_smoke.py tests/test_migrations.py -v
```

### Test structure (13 files)

| File | What it covers |
|------|----------------|
| `test_openapi_smoke.py` | App startup, OpenAPI schema generation |
| `test_migrations.py` | Alembic migration chain integrity |
| `test_db_layer.py` | Repository CRUD, soft delete, optimistic locking, multi-tenancy |
| `test_service_layer.py` | Lead service, PDF generation, automation task |
| `test_auth.py` | Login, logout, token invalidation, RBAC, roles, settings |
| `test_crm_core.py` | Leads, companies, customers, contacts, global search |
| `test_deals_tasks.py` | Deals pipeline, task CRUD, subtasks |
| `test_finance.py` | Products, quotations with line items, invoices, payments |
| `test_support.py` | Tickets, replies, SLA, activities, notifications |
| `test_reports_automation.py` | Dashboard, sales/leads/finance reports, automation rules |
| `test_platform.py` | Import jobs, attachments, email templates, invitations |
| `test_regression.py` | Regression tests for specific bugs |

---

## API Documentation

Once running, open:

- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc
- **OpenAPI JSON**: http://localhost:8000/api/v1/openapi.json

### Authentication

```bash
# 1. Register a new tenant + admin user
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"name":"My Company","admin_email":"admin@mycompany.com","admin_password":"SecurePass123!","admin_first_name":"Admin","admin_last_name":"User"}'

# 2. Login
curl -X POST http://localhost:8000/api/v1/auth/login \
  -F "username=admin@mycompany.com" \
  -F "password=SecurePass123!"

# 3. Use the access_token in requests
curl http://localhost:8000/api/v1/leads/ \
  -H "Authorization: Bearer <access_token>"
```

### API Response Envelope

All responses follow this standard structure:

```json
// Success (list)
{
  "success": true,
  "data": [...],
  "message": null,
  "meta": { "total": 100, "skip": 0, "limit": 50 }
}

// Success (single object)
{
  "success": true,
  "data": { "id": "...", "name": "..." },
  "message": null
}

// Error
{
  "success": false,
  "data": null,
  "message": "Validation error",
  "meta": { "errors": [...] }
}
```

---

## Modules

| # | Module | Key Endpoints |
|---|--------|---------------|
| 1 | Dashboard | `GET /reports/dashboard` |
| 2 | Leads | `GET/POST /leads/`, `POST /leads/{id}/convert`, `POST /leads/merge` |
| 3 | Companies | `GET/POST /companies/`, `GET /contacts/?company_id=` |
| 4 | Customers | `GET/POST /customers/` |
| 5 | Deals | `GET/POST /deals/`, `PUT /deals/{id}` (stage change) |
| 6 | Tasks | `GET/POST /tasks/`, `POST /tasks/{id}/subtasks` |
| 7 | Activities | `GET/POST /activities/` |
| 8 | Quotations | `GET/POST /quotations/`, `PUT /quotations/{id}/status` |
| 9 | Invoices | `GET/POST /invoices/`, `POST /invoices/{id}/payments`, `GET /invoices/{id}/payments` |
| 10 | Tickets | `GET/POST /tickets/`, `POST /tickets/{id}/replies` |
| 11 | Notifications | `GET /notifications/`, `PUT /notifications/{id}/read`, `POST /notifications/read-all` |
| 12 | Search | `GET /search/?q=` |
| 13 | Attachments | `POST /attachments/presigned-upload`, `POST /attachments/` |
| 14 | Users | `GET/POST /users/`, `POST /users/invite`, `POST /auth/2fa/setup` |
| 15 | Roles | `GET/POST /roles/` |
| 16 | Settings | `GET/PUT /settings/` |
| 17 | Reports | `GET /reports/dashboard`, `/reports/sales`, `/reports/leads`, `/reports/support`, `/reports/finance` |
| 18 | Import/Export | `POST /imports/job`, `GET /imports/job/{id}`, `GET /imports/export/{module}`, `POST /imports/bulk-actions/{module}` |
| 19 | Emails | `GET/POST /emails/templates`, `POST /emails/send` |
| 20 | Automation | `GET/POST /automations/`, `GET /automations/history/` |
| 21 | Products | `GET/POST /products/` |

---

## Security

- **JWT tokens**: access (8h) + refresh (30d). Token type is embedded in the JWT payload — access tokens cannot be used as refresh tokens.
- **Logout**: Sets `token_valid_after` in the DB. The auth dependency checks this on every request — tokens issued before logout are rejected immediately.
- **RBAC**: `RoleChecker` dependency enforces permission strings (e.g. `leads:write`) on every route. Permissions stored as JSONB in the `roles` table.
- **2FA**: TOTP via pyotp. Setup: `POST /auth/2fa/setup`, activate: `POST /auth/2fa/verify`.
- **Rate limiting**: SlowAPI + Redis infrastructure configured (limits defined in `app/core/config.py`). Route-level decorators (`@limiter.limit`) need to be added to individual endpoints to activate enforcement.
- **Multi-tenancy**: `tenant_id` enforced in every DB query by `GenericRepository`. Cross-tenant access is architecturally impossible.

---

## Background Jobs

TaskIQ workers run inside the backend container, consuming jobs from Redis.

### Scheduled jobs (cron)

| Job | Schedule | Description |
|-----|----------|-------------|
| `check_overdue_invoices` | 2 AM daily | Marks past-due invoices as Overdue |
| `process_recurring_tasks` | 3 AM daily | Creates next instance of recurring tasks |
| `send_payment_reminders` | 9 AM daily | Emails customers for invoices due in 3/7/14 days |

### On-demand jobs

- `process_import_task` — CSV import processing
- `send_email_task` — SMTP email dispatch with retry + DLQ
- `execute_automation_task` — Automation rule execution

---

## Deployment Commands

```bash
# Start everything
docker compose up -d

# Stop everything
docker compose down

# View logs
docker compose logs -f backend

# Rebuild after code changes
docker compose up -d --build backend

# Apply new migrations
docker exec crm_backend alembic upgrade head

# Run tests
docker exec crm_backend python -m pytest tests/ -v

# Access MinIO console
open http://localhost:9001
# Login: minioadmin / minioadmin

# Access Jaeger (traces, only with observability profile)
docker compose --profile observability up -d
open http://localhost:16686
```

---

## Credentials Reference

> These are the **default development credentials**. Change all of them in production.

| Service | URL | Username | Password |
|---------|-----|----------|----------|
| **FastAPI API** | http://localhost:8000/docs | — | — |
| **PostgreSQL** | localhost:5432 | `crm_user` | `crm_password` |
| **Redis** | localhost:6379 | — | — |
| **MinIO API** | localhost:9000 | `minioadmin` | `minioadmin` |
| **MinIO Console** | http://localhost:9001 | `minioadmin` | `minioadmin` |
| **Gotenberg** | http://localhost:3000 | — | — |
| **Jaeger UI** | http://localhost:16686 | — | — |

### First Admin Account

After running `POST /api/v1/auth/register`:

```json
{
  "name": "Your Company Name",
  "admin_email": "admin@yourcompany.com",
  "admin_password": "YourSecurePassword123!",
  "admin_first_name": "Admin",
  "admin_last_name": "User"
}
```

The admin gets all permissions automatically. Add more users via `POST /api/v1/users/invite`.

---

## Production Checklist

Before going to production:

- [ ] Change `SECRET_KEY` to a random 64-character string: `openssl rand -hex 32`
- [ ] Set real `SMTP_USER` and `SMTP_PASSWORD`
- [ ] Set `SENTRY_DSN` for error tracking
- [ ] Change MinIO credentials (`MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`)
- [ ] Set `ENVIRONMENT=production` in `.env`
- [ ] Set `POSTGRES_PASSWORD` to a strong password
- [ ] Enable HTTPS (reverse proxy — Nginx/Caddy)
- [ ] Set `BACKEND_CORS_ORIGINS` to your frontend domain only
