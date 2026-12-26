# Frontend notes

- `next.config.js` uses `output: 'export'`. There is no Next.js server: no API
  routes, rewrites, middleware or server-side rendering at run time.
- The site is served from GitHub Pages under `/Scout.io`, on a different origin
  from the API. Call the API only through `src/lib/api.ts`; a relative
  `fetch('/api/...')` goes to GitHub Pages and fails.
- Pages Router: each file in `src/pages` is already its own bundle.
- `NEXT_PUBLIC_*` values are baked in at build time and are public.

## Building a page

- Load with `useLoad` and show it with `<Loaded>`; that gives the waiting, failed and
  loaded states, and keeps the last data when a poll fails. Give an empty list an `EmptyState`.
- Start with `<PageHeader>`: it is the only `h1` and sets the tab title.
- Forms: `useSubmit` and `<Field>`. Errors of the API appear at the field they name.
  Create through `Once`, so that sending a form twice cannot create two things.
- Modal: `<Dialog>`. Result of an action: `useToast`. Delete what the API can restore with
  `useRemove`, which offers Undo; ask first only when it cannot be undone or takes other
  things with it.
- Colours: use the light Tailwind classes. Tints up to 300, text and borders turn dark by
  themselves (`tailwind.config.js`). Solid 600 to 900 backgrounds stay, with `text-white`.
- The API ends the session with `WWW-Authenticate` on a 401. Any other 401, such as a wrong
  password, is an ordinary error.

## Browser tests

`npm run build && npm run test:browser` opens every page in the installed Chrome with an
invented API (`e2e/fixtures.ts`): axe in both themes, layout shift, failures, empty lists,
phone width, keyboard. Use `BROWSER_CHANNEL=msedge` for Edge. Add a new page to `PAGES`.
