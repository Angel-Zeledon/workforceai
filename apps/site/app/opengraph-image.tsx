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
        {/* Top: text wordmark */}
        <div style={{ display: 'flex', fontSize: 64, fontWeight: 700, letterSpacing: '-0.02em' }}>
          mlflow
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
