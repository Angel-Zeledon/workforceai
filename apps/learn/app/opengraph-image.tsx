/**
 * Learning-site Open Graph image, prerendered to a static PNG at build time.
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

export const alt = 'Mymlflow Learning: machine learning theory and the data-science craft';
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
          <path fill="#f8fafc" d="M54.33 292V218.31H70.31L70.89 236.36L69.12 235.59Q70.47 229.62 73.58 225.41Q76.68 221.21 81.15 218.93Q85.62 216.65 90.98 216.65Q100.34 216.65 106.15 221.98Q111.96 227.31 113.53 236.52L111.1 236.55Q112.31 230.09 115.36 225.69Q118.41 221.29 123.02 218.97Q127.63 216.65 133.43 216.65Q141.13 216.65 146.62 219.87Q152.11 223.08 155.07 229.32Q158.02 235.56 158.02 244.61V292H140.36V249.25Q140.36 240.14 137.29 235.57Q134.23 231 127.8 231Q123.57 231 120.55 233.21Q117.53 235.42 115.9 239.6Q114.27 243.78 114.27 249.74V292H97.93V249.74Q97.93 240.72 95.15 235.86Q92.36 231 85.6 231Q81.37 231 78.35 233.21Q75.33 235.42 73.66 239.64Q71.99 243.87 71.99 249.74V292Z M188.57 292Q180.45 292 175.68 287.86Q170.9 283.72 170.9 274.56V194.02H188.57V272.76Q188.57 275.63 189.99 276.97Q191.41 278.31 194.06 278.31H199.47V292Z M212.98 292V215.47Q212.98 205.47 218.5 199.75Q224.01 194.02 235.67 194.02H250.08V207.74H238.98Q234.7 207.74 232.7 209.95Q230.7 212.16 230.7 216.37V292ZM202.49 232.03V218.31H249.05V232.03Z M274.75 292Q266.64 292 261.86 287.86Q257.09 283.72 257.09 274.56V194.02H274.75V272.76Q274.75 275.63 276.18 276.97Q277.6 278.31 280.25 278.31H285.66V292Z M323.91 293.66Q313 293.66 304.83 288.91Q296.66 284.16 292.17 275.48Q287.67 266.8 287.67 255.15Q287.67 243.42 292.17 234.81Q296.66 226.2 304.83 221.43Q313 216.65 323.91 216.65Q334.81 216.65 342.94 221.43Q351.06 226.2 355.56 234.81Q360.06 243.42 360.06 255.15Q360.06 266.8 355.56 275.48Q351.06 284.16 342.94 288.91Q334.81 293.66 323.91 293.66ZM323.91 279.36Q332.43 279.36 337.11 272.97Q341.79 266.58 341.79 255.15Q341.79 243.78 337.11 237.37Q332.43 230.95 323.91 230.95Q315.38 230.95 310.66 237.37Q305.94 243.78 305.94 255.15Q305.94 266.58 310.66 272.97Q315.38 279.36 323.91 279.36Z M381.72 292 359.53 218.31H377.64L391.88 272.02L406.73 218.31H422.13L437.03 272.02L451.36 218.31H469.46L447.27 292H429L414.43 242.62L399.91 292Z" />
          <rect x="54.33" y="336" width="145.14" height="18" rx="9" fill="#22d3ee" />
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
            Learn machine learning, the way data scientists work.
          </div>
          <div
            style={{
              fontSize: 32,
              color: '#bfdbfe',
              fontWeight: 400,
              maxWidth: 1000,
            }}
          >
            Free lessons on data, models, evaluation and MLOps, each with a screen to practise it.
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
          <div style={{ display: 'flex' }}>learning.mymlflow.com</div>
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
            Lessons · English and Spanish
          </div>
        </div>
      </div>
    ),
    { ...size },
  );
}
