# `apps/site` — agent maintenance guide

The marketing landing page at mlflow.es. Single page, static export.

## Layout

```
app/page.tsx                 composes the sections
app/(home)/sections/         Hero, ProductPreview, Features, Pricing, Contact, Faq
components/                  SiteHeader, SiteFooter, Wordmark
lib/app-url.ts               APP_URL, LOGIN_URL, SALES_URL, LICENSE_PRICE
```

## Rules

- Product name is **mlflow** (lowercase wordmark). Commercial, private
  product: no open-source positioning, no repository links.
- Pricing: platform license $20,000 USD. Primary CTA is "Contact sales"
  (`SALES_URL`, mailto with subject "mlflow license inquiry"). Existing
  customers get a small "Sign in" link (`LOGIN_URL`). No self-serve sign-up.
- Only list features the product really has. No invented SLAs or numbers.
- Design: Tailwind tokens (`ink-*` flip in dark mode via CSS variables in
  `app/globals.css`, `accent-*`, `surface`, `canvas`, `line`), Geist, lucide
  icons, no emojis, light and dark, usable at 375px.
- Keep the static export working (`output: 'export'`); metadata routes
  need `export const dynamic = 'force-static'`.
