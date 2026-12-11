# TimeFix

Service-business management and operational control system for a small technical
service business (electrical, refrigerator, AC, plumbing).

**Current status: roadmap Phases 0–5 implemented and awaiting owner
acceptance.** Phase 1–2 (secure shell, customers, scheduling and jobs), Phase 3
(all four module detail forms + example catalog items), Phase 4A (quotations,
invoices, payments, refunds, expenses, profit), Phase 4B (equipment, follow-ups,
complaints, feedback) and Phase 5 (reports, audited CSV exports, PWA polish,
security headers, performance indexes) are in place. 252 automated tests pass,
along with ruff, Django checks, production `check --deploy`, migration drift and
a real backup/restore drill. Working today: phone/password login with throttling,
employees and roles, business settings, module toggles, customers and addresses
with duplicate warnings, the Bengali-ready mobile UI shell (light/dark), audit
log, PWA manifest/service worker with an update banner, health endpoint, and
backup/restore scripts. Scheduling is live: service catalog, jobs with annual
numbering, server-side capacity/buffer/working-hours validation with a per-day
advisory lock (no overbooking), owner-only audited overrides, the full status
workflow, job tasks and parts, customer job history, the Today dashboard, and
filtered job lists. Real use still requires the owner walkthrough, final
branding/answers in `docs/OPEN_QUESTIONS.md`, and a deployment with HSTS/HTTPS.

## Local development

Requirements: Python 3.13+, PostgreSQL 16+, Node.js 20+.

1. Create the environment and install dependencies:

   ```bash
   python3.13 -m venv .venv
   .venv/bin/pip install -e ".[dev]"
   ```

2. Copy `.env.example` to `.env` and set `SECRET_KEY`, `DATABASE_URL`, and
   `ALLOWED_HOSTS` for your machine. Never commit `.env`.

3. Build static assets and prepare the database:

   ```bash
   npm ci
   npm run build
   .venv/bin/python manage.py migrate
   ```

4. Create the first owner account (once, interactive):

   ```bash
   .venv/bin/python manage.py bootstrap_owner
   ```

   In local development the sign-in page also shows a **Fill demo credentials**
   button that inserts `DEMO_LOGIN_PHONE` / `DEMO_LOGIN_PASSWORD` from `.env`.
   It only renders while `DEBUG=True`; never enable `DEMO_LOGIN` in production.

5. Run the development server and tests:

   ```bash
   .venv/bin/python manage.py runserver
   .venv/bin/pytest
   ```

6. Optional maintenance commands:

   ```bash
   .venv/bin/ruff check . && .venv/bin/ruff format --check .
   .venv/bin/python manage.py check
   .venv/bin/python scripts/translations.py   # refresh + compile Bengali catalog
   ./deploy/backup/backup.sh --dir /var/backups/timefix
   ```

## What works now

- Phone-based login, owner/technician roles, password reset by owner
- Customers and multiple addresses, duplicate warnings, archive/restore
- Business settings (capacity, buffer, hours, grace) with audited changes
- Four service modules with safe enable/disable and a service catalog
- Capacity-aware scheduling that blocks overbooking, overlap, and off-hours
- Job lifecycle with arrival/start/completion, delays, cancel, no-show, reschedule
- Job record with problem/diagnosis/work, checklist, parts, and history
- Electrical module details (wiring/voltage/safety checks) on the job page
- Air conditioning module details (unit, tonnage, gas, pressures) on the job page
- Refrigerator module details (brand, gas, leak and compressor checks) on the job page
- Plumbing module details (pipe material, leak location, pressure test) on the job page
- Example catalog items for all four trades (owner edits names, prices, warranty)
- Quotations with lines, discounts, statuses and audit (not revenue)
- Invoices with atomic numbering, locking, partial payments, refunds, voiding
- Expenses (direct vs operating), financial summary, receivables and job profit
- Equipment register with assignment, retirement and maintenance history
- Follow-ups, contact log, complaints, feedback and dashboard alerts
- Reports: revenue, on-time arrival, repeat customers, outstanding invoices,
  operations snapshot and audited CSV exports
- Today dashboard, customer job history, filtered/paginated job lists
- htmx partial updates: boosted navigation with a progress bar, live list
  filtering/pagination, and in-place job status, checklist and parts actions
- Bengali/English interface via gettext, light/dark/system theme, installable PWA
- Append-only audit log, health endpoint, backup/restore scripts

## Remaining before real business use

- Owner walkthrough and sign-off for Phases 3–5.
- Answer the open questions that affect money/privacy/branding
  (`docs/OPEN_QUESTIONS.md`).
- Choose a host, enable HTTPS/HSTS and complete the pre-launch checklist
  (`docs/DEPLOYMENT.md`), then enter data through `bootstrap_owner`.

## Documentation

The canonical blueprint is in [`docs/`](docs/README.md). Start with:

1. [docs/README.md](docs/README.md) — document map and decision legend
2. [docs/PRD.md](docs/PRD.md) — product requirements
3. [docs/BUSINESS_RULES.md](docs/BUSINESS_RULES.md) — canonical business rules
4. [docs/FINANCE.md](docs/FINANCE.md) — money definitions and formulas
5. [docs/DATABASE.md](docs/DATABASE.md) — data model
6. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — modular monolith design
7. [docs/UI_UX.md](docs/UI_UX.md) — design system
8. [docs/ROADMAP.md](docs/ROADMAP.md) — implementation phases
9. [docs/OPEN_QUESTIONS.md](docs/OPEN_QUESTIONS.md) — decisions needed
10. [docs/AI_RULES.md](docs/AI_RULES.md) — mandatory rules for coding agents

## Key constraints

- Reliability and punctuality before job volume; capacity is configurable and
  never auto-increased.
- No automatic overbooking; overrides require Owner approval, reason, and audit.
- No inventory/parts-selling in Phase 1; customer-purchased parts are never
  business revenue.
- No training platform inside TimeFix.
- Mobile-first, Bengali-ready, light/dark, accessible, minimal UI.
- Modular monolith; no microservices, SPA framework, or unnecessary dependencies.

## For AI coding agents

Read [`AGENTS.md`](AGENTS.md) and [`docs/AI_RULES.md`](docs/AI_RULES.md) before
doing anything. Roadmap Phases 0–5 are implemented. Do not change business
rules, money behavior or scope without owner approval; real use still needs
owner sign-off and a production deployment.
