# Frontend notes

- `next.config.js` uses `output: 'export'`. There is no Next.js server: no API
  routes, rewrites, middleware or server-side rendering at run time.
- The site is served from GitHub Pages under `/Scout.io`, on a different origin
  from the API. Call the API only through `src/lib/api.ts`; a relative
  `fetch('/api/...')` goes to GitHub Pages and fails.
- Pages Router: each file in `src/pages` is already its own bundle.
- `NEXT_PUBLIC_*` values are baked in at build time and are public.
