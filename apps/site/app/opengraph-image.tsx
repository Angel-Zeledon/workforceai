/**
 * Site-wide Open Graph image, prerendered to a static PNG at build time.
 *
 * Next.js's file-based convention picks this up automatically: every
 * page inherits this image as its OG / Twitter card unless it ships
 * its own `opengraph-image.tsx` next to its page.
 *
 * Static export prerenders the ImageResponse to `/opengraph-image.png`
 * at build time — no runtime image generation in production.
 */
import { ImageResponse } from 'next/og';

// Static export requires explicit force-static on metadata routes.
export const dynamic = 'force-static';

export const alt = 'mymlflow — machine learning, built visually';
export const size = { width: 1200, height: 630 };
export const contentType = 'image/png';


export default async function OgImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: '100%',
          height: '100%',
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'space-between',
          padding: '80px',
          background:
            'linear-gradient(135deg, #09090b 0%, #172554 55%, #2563eb 100%)',
          fontFamily: 'sans-serif',
          color: '#fff',
        }}
      >
        {/* Top: brand tile */}
        <div style={{ display: 'flex', width: 392, height: 134, borderRadius: 29, boxShadow: '0 0 0 2px rgba(255,255,255,0.22)' }}>
          <svg width="392" height="134" viewBox="0 0 280 96">
            <rect width="280" height="96" rx="21" fill="#0f1e45" />
            <path fill="#f8fafc" d="M10.36 71.03V25.11H20.31L20.68 36.35L19.58 35.87Q20.42 32.16 22.35 29.53Q24.29 26.91 27.07 25.49Q29.86 24.07 33.2 24.07Q39.03 24.07 42.65 27.39Q46.27 30.71 47.25 36.46L45.74 36.48Q46.49 32.45 48.39 29.71Q50.29 26.96 53.17 25.52Q56.04 24.07 59.65 24.07Q64.45 24.07 67.87 26.08Q71.3 28.08 73.14 31.97Q74.98 35.86 74.98 41.5V71.03H63.97V44.39Q63.97 38.71 62.06 35.86Q60.15 33.02 56.14 33.02Q53.51 33.02 51.63 34.39Q49.74 35.77 48.73 38.38Q47.71 40.98 47.71 44.7V71.03H37.53V44.7Q37.53 39.07 35.79 36.05Q34.06 33.02 29.84 33.02Q27.21 33.02 25.33 34.39Q23.45 35.77 22.4 38.4Q21.36 41.03 21.36 44.7V71.03Z M94.13 71.03Q89.07 71.03 86.1 68.45Q83.12 65.87 83.12 60.16V9.97H94.13V59.04Q94.13 60.83 95.02 61.66Q95.9 62.5 97.55 62.5H100.92V71.03Z M109.46 71.03V23.34Q109.46 17.11 112.9 13.54Q116.34 9.97 123.6 9.97H132.58V18.52H125.66Q122.99 18.52 121.75 19.9Q120.5 21.27 120.5 23.9V71.03ZM102.92 33.66V25.11H131.94V33.66Z M148.07 71.03Q143.01 71.03 140.04 68.45Q137.06 65.87 137.06 60.16V9.97H148.07V59.04Q148.07 60.83 148.96 61.66Q149.84 62.5 151.49 62.5H154.87V71.03Z M178.82 72.06Q172.02 72.06 166.93 69.1Q161.84 66.15 159.04 60.74Q156.23 55.33 156.23 48.07Q156.23 40.76 159.04 35.39Q161.84 30.03 166.93 27.05Q172.02 24.07 178.82 24.07Q185.61 24.07 190.68 27.05Q195.74 30.03 198.55 35.39Q201.35 40.76 201.35 48.07Q201.35 55.33 198.55 60.74Q195.74 66.15 190.68 69.1Q185.61 72.06 178.82 72.06ZM178.82 63.15Q184.13 63.15 187.05 59.17Q189.96 55.19 189.96 48.07Q189.96 40.98 187.05 36.98Q184.13 32.98 178.82 32.98Q173.5 32.98 170.56 36.98Q167.62 40.98 167.62 48.07Q167.62 55.19 170.56 59.17Q173.5 63.15 178.82 63.15Z M214.97 71.03 201.14 25.11H212.42L221.3 58.58L230.55 25.11H240.15L249.43 58.58L258.36 25.11H269.64L255.82 71.03H244.43L235.35 40.26L226.3 71.03Z" />
            <rect x="10.36" y="79.03" width="90.57" height="7" rx="3.5" fill="#22d3ee" />
          </svg>
        </div>

        {/* Middle: headline */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <div
            style={{
              fontSize: 78,
              fontWeight: 700,
              lineHeight: 1.05,
              letterSpacing: '-0.02em',
              maxWidth: 1000,
            }}
          >
            Machine learning, built visually.
          </div>
          <div
            style={{
              fontSize: 32,
              color: '#bfdbfe',
              fontWeight: 400,
              maxWidth: 1000,
            }}
          >
            Connect a dataset, transform every column, train any algorithm, then compare, version and export.
          </div>
        </div>

        {/* Bottom: domain + version stripe */}
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            fontSize: 28,
            color: '#cdd6e6',
          }}
        >
          <div style={{ display: 'flex' }}>mymlflow.com</div>
          <div
            style={{
              display: 'flex',
              padding: '10px 22px',
              borderRadius: 999,
              background: 'rgba(37, 99, 235, 0.25)',
              border: '1px solid rgba(96, 165, 250, 0.5)',
              color: '#fff',
              fontWeight: 500,
            }}
          >
            Platform license · Contact sales
          </div>
        </div>
      </div>
    ),
    { ...size },
  );
}
