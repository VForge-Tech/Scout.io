# 0007 One guarded client for tenant-supplied addresses

**Decision.** Everything a tenant can point us at goes through `app/core/net/`:
website and API sources, Git, SQL, and later webhooks.

- Schemes: `http` and `https` (Git: `https` only).
- Resolve the name, and refuse if any address is not globally routable: private,
  loopback, link-local (which covers cloud metadata), shared, multicast,
  reserved, and IPv4 embedded in IPv6.
- Connect to the address that was checked, so a second DNS answer cannot change
  the target. TLS still verifies the original host name.
- Follow at most 3 redirects and check each one. Drop credentials when the host changes.
- Cap response size and total time.
- `OUTBOUND_ALLOW_PRIVATE_HOSTS` lists exceptions for self-hosted installs whose
  sources are internal. Empty by default.

**SQL connector.** PostgreSQL and MySQL drivers only, chosen by us rather than
the URI; a single `SELECT` or `WITH`; read-only transaction; row and time caps.
The tenant's database permissions remain the real control, so the guide asks for
a read-only user.

**Known limits.** Git and database drivers open their own sockets. For them the
address is checked immediately before use and, where the driver allows, pinned;
the remaining gap is small but real. Closing it needs a network rule: run the
ingestion worker where the platform blocks private ranges. Do both in production.

**Rejected.** A block list of host names (trivially bypassed); an egress proxy
alone (right for later, but self-hosters would run without it).
