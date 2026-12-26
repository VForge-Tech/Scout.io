# Widget notes

- Runs on customers' sites, so its origin is never the API's origin. Changes to
  CORS or CSP on the API affect it.
- Its contract with the API is `POST /api/v1/widget/sessions`, then
  `POST /api/v1/widget/messages/stream` with the session token as Bearer, and
  `POST /api/v1/widget/messages` as fallback. The token identifies the session.
- Bundle size matters more here than in the dashboard.
