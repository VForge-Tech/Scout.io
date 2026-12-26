# 0003 Forced row-level security with an application role

**Decision.**
1. Policies on every tenant table, plus `organizations`,
   `usage_billing_records` and `knowledge_vectors`, with `FORCE ROW LEVEL SECURITY`.
2. Two database roles. The migration role owns the tables. The application role
   (`scout_app`) owns nothing and is neither superuser nor `BYPASSRLS`.
3. The organization is stored on the SQLAlchemy session and applied with
   `set_config(..., is_local => true)` in an `after_begin` hook, so every
   transaction gets it, including those after `commit()`.
4. Policies read `NULLIF(current_setting('app.current_org_id', true), '')::uuid`.
   No context means no rows, not an error.
5. Lookups that happen before the organization is known (login by email, API key
   by hash, widget session creation, Razorpay events) use an explicit platform
   session, kept to that lookup. After it the session is bound to one organization.
6. In production the application refuses to start as a superuser or
   `BYPASSRLS` role. Elsewhere it logs a warning.

**Why.** The existing policies did nothing: the compose role is a superuser, the
tables were not forced, and the setting vanished at the first commit.

**What this protects against, and what it does not.** It stops a forgotten
`WHERE organization_id = ...`. It does not stop an attacker who can already run
arbitrary SQL as the application, because that role can set the variables itself.

**Rejected.**
- `SET` for the whole connection: leaks to the next request through the pool,
  and breaks with PgBouncer in transaction mode.
- A schema or database per tenant: migrations and pools multiply with tenants.
  Reconsider for a customer who contractually needs separation.
- `SECURITY DEFINER` functions for each pre-login lookup: tighter, more moving
  parts. A reasonable next step.

**Consequences.** Tests run on PostgreSQL. `messages` is checked through a
subquery on `sessions`, so its foreign key index (phase 2) matters. Data
migrations must set the platform flag.
