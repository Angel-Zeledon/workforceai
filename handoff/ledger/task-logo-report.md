# Task: logo assets (branch feat/studio-v2-logo)

Status: done. Commit: see `git log -1` on feat/studio-v2-logo (worktree sv2-logo).

- Text outlined from Geist variable (fontsource, wght=600 instanced with fontTools, shaped with harfbuzz incl. kerning, letter-spacing -5). Cyan bar aligned to glyph bounds: x=69.5, width=136.5 (reference was 84/120, now matches real "ml" extents).
- Generator: scripts/brand/outline_logo.py (needs fonttools, brotli, uharfbuzz; pip, dev only) and scripts/brand/render_icons.mjs (needs sharp + png-to-ico installed ad hoc; NOT added to any app package.json).
- Assets in apps/{site,web}/public/brand/: logo-tile.svg, favicon.svg, favicon-{16,32,48,96,192,512}.png, apple-touch-icon.png, favicon.ico (16/32/48); plus public/favicon.svg, favicon.ico, site.webmanifest (theme #0f1e45).
- Site: Wordmark.tsx now inline SVG tile (size prop, default 32); layout.tsx icons/apple/manifest/viewport themeColor; opengraph-image.tsx uses tile.
- Web: components/BrandMark.tsx (size prop, aria-label mlflow, named + default export); index.html icons/manifest/theme-color. Layout untouched.
- Verified: site `npm run build` OK; web typecheck + build OK. Shots in qa-shots/logo-landing-header.png, logo-favicon-16-32-zoom.png.
- Caveat: the word is illegible at 16px (reads as a light band + cyan bar) and mushy at 32px; inherent to a six-letter wordmark in a tiny tile. Consider a tight "m" crop favicon if the owner wants legibility in tabs.
- Site node_modules: ran `npm ci` in sv2-logo/apps/site (ignored by git).

## Fix round 1
- Root cause of the illegible tile: the initial outlines were all .notdef boxes (woff2 was handed to HarfBuzz). Fixed (f.flavor=None); glyphs now real Geist 600 with kerning.
- Lockup 280x96 (radius 21, word + cyan bar under "ml") is the default for site Wordmark (36px tall) and web BrandMark (28px default, `variant: 'lockup'|'tile'|'mark'`).
- Favicon.svg/.ico/16/32/48 use the bold "m" + bar mark; 96/192/512, apple-touch, manifest, OG use the full word tile. Assets also include logo-lockup.svg, logo-mark.svg.
- Verified: site build OK, web typecheck+build OK. Screenshots: qa-shots/logo-landing-header-1x.png, -2x.png, logo-favicon-16-32-zoom.png. Word reads at 36px; "m" reads at 16 and 32.

## Icon (stacked) - branch feat/studio-v2-icon
- App icon/favicon is now a stacked wordmark: navy #0f1e45 square (rx 113/512 = 22%), "ml" white #f8fafc line 1, "flow" cyan #22d3ee line 2, left-aligned on the same ink edge (x=60), "flow" fills the content width, leading 0.80.
- `tile` = Geist 600 (512/192/96, apple-touch 180, manifest). `mark` = Geist 700 for <=48px (favicon.svg/.ico, 16/32/48 PNG). BrandMark variants `tile` and `mark` (web) and Wordmark (site) render these; lockup 280x96 unchanged; Layout already passes variant 'mark' when collapsed.
- OG image used the old tile, so it now uses the lockup (scaled 392x134).
- Generator: scripts/brand/outline_logo.py + render_icons.mjs (same prerequisites as before).
- Verified: site build OK, web typecheck + build OK. Shots: qa-shots/icon-512.png, icon-sizes.png (512/180/48/32/16 at native size, plus 5x nearest-neighbour zoom of 48/32/16). Legible at 512/180/48/32; at 16px "ml"/"flow" resolve as two lines of text (colour-split) but are not readable letters, inherent at that size. A real browser-tab capture was not possible headless.
- node_modules in sv2-icon are junctions (web -> studio-v2, site -> sv2-logo).
