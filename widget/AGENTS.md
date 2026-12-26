# Widget notes

- Runs on customers' sites, so its origin is never the API's origin. Changes to
  CORS or CSP on the API affect it.
- Its contract with the API is `POST /api/v1/widget/sessions`, then
  `POST /api/v1/widget/messages/stream` with the session token as Bearer, and
  `POST /api/v1/widget/messages` as fallback. The token identifies the session.
- `dist/scout-widget.js` is for a `<script>` tag and contains React (160 kB, 51 kB
  compressed). `dist/scout-widget.esm.js` is for React applications and does not.
- GitHub Pages serves it under `/widget/v1/`; embed codes use that address, so
  `v1` must keep accepting the same `ScoutWidget.init` options.
- The API answers every origin on `/api/v1/widget/` and only there.
- Bundle size matters more here than in the dashboard.
- `ScoutWidget.init` draws inside a shadow root, so that a site's CSS cannot break it. Put styles into
  the component, not into `document.head`. Options are documented in `USERMANUAL.md`.
