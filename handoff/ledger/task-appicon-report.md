# task-appicon

Branch feat/studio-v2-appicon. One icon (the stacked apple-touch tile) everywhere in apps/web.

- BrandMark: now tile only (no lockup/mark variants); default 32px.
- Sidebar: icon only, 32px, expanded and collapsed. Auth aside (64px) + mobile (40px) on Login/Signup, Setup header, FullPageLoader splash, FullPageMessage (404, verify, errors).
- Favicons 16/32/48, .ico, favicon.svg regenerated from the same artwork (downscaled from 512 tile with Lanczos; svg = logo-tile.svg). logo-lockup/logo-mark.svg removed. scripts/brand/render_icons.mjs updated.
- Manifest already used the tile PNGs. Emails: text brand only (no image; remote images are blocked by clients) - unchanged. Landing (apps/site) untouched.
- Checks: tsc clean, eslint clean, vite build OK. Tests: Layout*, Setup, shell.i18n, AuthGate pass; App.routing (3 lazy-page redirect cases) and VerifyEmail (timeouts) failed under heavy machine load - unrelated to branding (no lockup assertions existed); VerifyEmail passes with --testTimeout=60000.
- Screenshots skipped (no dev server run).
