# `apps/site` — mymlflow.com

Marketing landing page for mymlflow: product preview, features, pricing
(platform license, contact sales) and FAQ. Next.js static export, Tailwind,
Geist. mymlflow Labs lives at https://labs.mymlflow.com and mymlflow Office at https://office.mymlflow.com; https://app.mymlflow.com is the portal to pick one.

## Run locally

```bash
cd apps/site
npm install
npm run dev    # http://localhost:3021
```

## Build

```bash
npm run build  # static export to ./out
npm run typecheck
npm run lint
```

Sales contact, price and login URL are constants in `lib/app-url.ts`.
