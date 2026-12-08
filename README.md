# TimeFix

Service-business management and operational control system for a small technical
service business (electrical, refrigerator, AC, plumbing).

**Current status: Milestone 1 — Project Foundation implemented.** The Django
project runs against PostgreSQL, the custom phone-based user model and initial
migration exist, and the base template, error pages, Tailwind build, HTMX
vendor asset, health endpoint, and test/lint tooling are working. Later
milestones (authentication flows, customers, scheduling, and finance) require
explicit owner approval before implementation.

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

4. Run the development server and tests:

   ```bash
   .venv/bin/python manage.py runserver
   .venv/bin/pytest
   ```

## What it will do

- Central customers and service history
- Capacity-aware scheduling that prevents overbooking
- Job lifecycle with arrival/start/completion and delay tracking
- Four independently enableable service modules
- Job parts (no stock inventory in Phase 1)
- Quotations, invoices, partial payments, expenses, receivables, profit
- Equipment/tools register, follow-ups, complaints, feedback
- Business reports and a mobile-first, Bengali-ready UI (light/dark)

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
doing anything. Milestone 1 is complete; do not start the next milestone until
the owner reviews it and gives explicit approval.
