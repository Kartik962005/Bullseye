# Bullseye website

The website of [bullseye.help](https://www.bullseye.help): Next.js 16 (App Router), React 19 and TypeScript, with plain CSS.

## Run it

Node 20.9 or newer. Copy the `NEXT_PUBLIC_` lines of `../.env.example` into `.env.local`, then:

```bash
npm install
npm run dev
```

It opens on http://localhost:3000 and reads the backend at `BACKEND_URL` (or `NEXT_PUBLIC_BACKEND_URL`), which is `http://127.0.0.1:8000` when neither is set.

Before a push:

```bash
npx tsc --noEmit
npm run lint
npm run build
```

## Where things are

| Folder | What it holds |
| --- | --- |
| `app/` | The pages: tonight's calls (`/`), one share (`/stock/[ticker]`), the screener and its lists (`/screens`), the record (`/record`), questions (`/ask-ai`) |
| `app/api/` | `backend/` passes calls on to the API, `tonight/` and `market/` serve what the pages refresh themselves with |
| `components/site/` | What every page shares: header, search, windows, rolling numbers, the closing block |
| `components/<page>/` | The parts of one page |
| `lib/` | Wording, dates, prices, indicators, the market calendar; no React except the `use…` hooks |
| `lib/server/` | Reads the backend and the nightly market table; never sent to the browser |

## How the data reaches a page

The server writes the real calls, prices and names into the page, so it reads well before any script has run. The browser then asks once for something newer. If the backend is asleep or fails, the last good page stays up. During `next build` the pages are allowed to be empty, and they fill in on the first visit.

The look is described in [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md).
