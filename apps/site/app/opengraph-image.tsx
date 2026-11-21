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

export const alt = 'mlflow — machine learning, built visually';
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
        <div style={{ display: 'flex', width: 112, height: 112, borderRadius: 25, boxShadow: '0 0 0 2px rgba(255,255,255,0.22)' }}>
        <svg width="112" height="112" viewBox="0 0 512 512">
          <rect width="512" height="512" rx="113" fill="#0f1e45" />
          <path fill="#f8fafc" d="M69.52 292V194.02H141.97V292ZM74.07 287.03H137.42V198.99H74.07ZM75.18 289.65 72.28 285.65 136.31 196.37 139.21 200.37ZM136.31 289.65 72.28 200.37 75.18 196.37 139.21 285.65Z M133.52 292V194.02H205.97V292ZM138.07 287.03H201.42V198.99H138.07ZM139.18 289.65 136.28 285.65 200.31 196.37 203.21 200.37ZM200.31 289.65 136.28 200.37 139.18 196.37 203.21 285.65Z M197.52 292V194.02H269.97V292ZM202.07 287.03H265.42V198.99H202.07ZM203.18 289.65 200.28 285.65 264.31 196.37 267.21 200.37ZM264.31 289.65 200.28 200.37 203.18 196.37 267.21 285.65Z M261.52 292V194.02H333.97V292ZM266.07 287.03H329.42V198.99H266.07ZM267.18 289.65 264.28 285.65 328.31 196.37 331.21 200.37ZM328.31 289.65 264.28 200.37 267.18 196.37 331.21 285.65Z M325.52 292V194.02H397.97V292ZM330.07 287.03H393.42V198.99H330.07ZM331.18 289.65 328.28 285.65 392.31 196.37 395.21 200.37ZM392.31 289.65 328.28 200.37 331.18 196.37 395.21 285.65Z M389.52 292V194.02H461.97V292ZM394.07 287.03H457.42V198.99H394.07ZM395.18 289.65 392.28 285.65 456.31 196.37 459.21 200.37ZM456.31 289.65 392.28 200.37 395.18 196.37 459.21 285.65Z" />
          <rect x="69.5" y="336" width="136.5" height="18" rx="9" fill="#22d3ee" />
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
          <div style={{ display: 'flex' }}>mlflow.es</div>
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
