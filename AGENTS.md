# AGENTS.md — TimeFix Coding Agent Entry Point

**Read this file first. Then read the canonical docs before touching code.**
The Phase 0 blueprint is approved and **all roadmap phases (1–5) are
implemented**: auth, employees, settings, modules, customers, UI shell, i18n,
audit, PWA, backup, catalog, jobs, scheduling, lifecycle, dashboard, finance
(quotations, invoices, payments, expenses, profit), operations (equipment,
follow-ups, complaints, feedback), reports and CSV exports.
Real use still needs owner sign-off and a production deployment. Do not change
business rules, money behavior or scope without explicit approval.

## Required Reading Order

1. [`docs/README.md`](docs/README.md) — document map, terminology, precedence
2. [`docs/AI_RULES.md`](docs/AI_RULES.md) — mandatory workflow and standards
3. [`docs/BUSINESS_RULES.md`](docs/BUSINESS_RULES.md) — canonical rules
4. [`docs/FINANCE.md`](docs/FINANCE.md) — money definitions/formulas
5. [`docs/DATABASE.md`](docs/DATABASE.md) — schema and constraints
6. [`docs/JOB_WORKFLOW.md`](docs/JOB_WORKFLOW.md) — lifecycle/statuses
7. [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — boundaries and patterns
8. [`docs/UI_UX.md`](docs/UI_UX.md) — design tokens/components/accessibility
9. [`docs/ROADMAP.md`](docs/ROADMAP.md) — current milestone and exit criteria
10. [`docs/OPEN_QUESTIONS.md`](docs/OPEN_QUESTIONS.md) — assumptions; ask before
    assuming

## Non-Negotiables

- **Reliability before volume.** Never auto-increase capacity; capacity/overlap
  validation is server-side. Overrides require Owner permission, reason, audit.
- **No data destruction.** No hard deletes of customers/jobs/financial records;
  no destructive DB operations without explicit approval + backup.
- **Invoices are financial truth.** Issued invoices/payments are immutable;
  correct via void/refund/reissue.
- **Customer-purchased parts are never revenue or cost.**
- **Module disable never deletes data**; disabled modules accept no new jobs but
  existing jobs can be completed/billed.
- **Money uses Decimal** (2dp, ROUND_HALF_UP); never floats.
- **No scope creep:** no inventory, training platform, SPA framework,
  microservices, offline data caching, SMS gateways, or multi-branch work unless
  explicitly approved and documented.
- **Security:** server-side authorization, CSRF, secrets in env only, audit
  sensitive actions, no sensitive data in logs or PWA caches.
- **i18n/design:** all UI text via gettext; colors only via semantic design
  tokens; mobile-first and accessible.
- **HTMX:** partial endpoints are an enhancement only. Every action keeps a
  working non-JS form/link fallback and runs the same server-side
  authorization, validation and audit logic; never trust client IDs or amounts.

## Workflow

1. Inspect existing code and docs; confirm the current milestone.
2. Make a small, reviewable change; add tests for business logic.
3. Run lint, Django checks, and the relevant tests; fix failures.
4. Update canonical docs when behavior/schema/dependencies change.
5. Stop at the milestone checkpoint and report: files changed, tests run,
   docs updated, risks/assumptions.

Ask when a decision materially affects money, scheduling, permissions, privacy,
or data retention. Never invent business requirements; record provisional
assumptions in `docs/OPEN_QUESTIONS.md`.

## Commands

- Setup: `python3.13 -m venv .venv` then `.venv/bin/pip install -e ".[dev]"`
- Environment: copy `.env.example` to `.env`; PostgreSQL is required.
- Dev server: `.venv/bin/python manage.py runserver`
- Tests: `.venv/bin/pytest` (PostgreSQL required)
- Lint/format: `.venv/bin/ruff check .` / `.venv/bin/ruff format .`
- Django checks: `.venv/bin/python manage.py check`; production:
  `ENVIRONMENT=production DEBUG=False .venv/bin/python manage.py check --deploy`
- Migrations: `.venv/bin/python manage.py makemigrations` /
  `.venv/bin/python manage.py migrate`; drift check:
  `.venv/bin/python manage.py makemigrations --check --dry-run`
- First owner account: `.venv/bin/python manage.py bootstrap_owner`
- Translations: `.venv/bin/python scripts/translations.py` (refreshes
  `locale/bn/LC_MESSAGES/django.po` and compiles `django.mo` via `pybabel`)
- Backup/restore: `deploy/backup/backup.sh` / `deploy/backup/restore.sh`
  (see `deploy/backup/README.md`; never restore over live data without approval)
- CI: `.github/workflows/ci.yml` runs lint, Django checks, migration drift,
  tests, and the CSS build against PostgreSQL 16
- CSS build: `npm ci` then `npm run build` (source: `assets/css/input.css`;
  output: `static/css/app.css`)
- Static files (prod): `ENVIRONMENT=production .venv/bin/python manage.py collectstatic --noinput`
- Never run destructive production commands from a coding session.

When commands change, update this file in the same change.
