# 0008 Cookie sessions once there is one site

**State.** Session rows, rotation and logout on the server are done. The cookie waits for a
domain from the owner.

**Decision.** Move the dashboard from `localStorage` tokens to an `HttpOnly`,
`Secure`, `SameSite=Lax` refresh cookie with rotation and reuse detection, and a
short access token held in memory. Server-side session rows make logout and
"sign out everywhere" real. State-changing calls check `Origin` and a CSRF token.

**Why not now.** The dashboard is on `vforge-tech.github.io` and the API on
another site. Browsers treat that cookie as third-party and increasingly block
it. Both must share a registrable domain, for example `app.example.com` and
`api.example.com`.

**Until then.** Access tokens last 30 minutes, also after logout. A refresh token works once,
and logout or a second use ends the session. The dashboard renews by itself, and
the content security policy limits what an injected script could do. The widget
keeps its bearer token: it runs on customers' sites, where cookies would not work.

**Rejected.** `SameSite=None` cookies across two sites: blocked in Safari, and
needs the most CSRF care.
