---
description: Add a table or column with migration, model, repository and tests
argument-hint: "[table or column description]"
---

Add: **$ARGUMENTS**

Follow the project's schema conventions exactly:

- UUIDv7 for internal ids; prefixed slugs for readable keys.
- `tenant_id TEXT` on anything holding content, even when it is always
  `'GLOBAL'` today.
- `NUMERIC(14,2)` plus an ISO 4217 currency column for money. Never a float.
- ISO 3166-2 for jurisdictions, ISO 8601 for dates, `TIMESTAMPTZ` in UTC for
  events.
- External codes are attributes with a validity window, never primary keys.

Produce, in this order:

1. The Alembic migration, upgrade and downgrade both working.
2. The SQLAlchemy model in the right `core/db/models/` file, or a new one if
   that file would pass 400 lines.
3. The repository methods, named `fetch_` / `insert_` / `upsert_` / `touch_`.
4. Integration tests covering the constraints, not just the happy path.
5. If the table holds content, a row-level security policy and a test that it
   blocks a cross-tenant read.

Then tell me which invariants the new table touches.
