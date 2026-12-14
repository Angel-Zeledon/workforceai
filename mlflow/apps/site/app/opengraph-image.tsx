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

export const alt = 'mymlflow — mymlflow Office and mymlflow Labs, two independent products';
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
        <div style={{ display: 'flex', width: 507, height: 134, borderRadius: 29, boxShadow: '0 0 0 2px rgba(255,255,255,0.22)' }}>
          <svg width="507" height="134" viewBox="0 0 363 96">
            <rect width="363" height="96" rx="21" fill="#0f1e45" />
            <path fill="#f8fafc" d="M29.94 61.1V23.72H38.04L38.34 32.88L37.44 32.48Q38.13 29.46 39.7 27.32Q41.28 25.19 43.54 24.03Q45.81 22.88 48.53 22.88Q53.27 22.88 56.22 25.58Q59.17 28.28 59.97 32.96L58.73 32.97Q59.35 29.7 60.9 27.46Q62.44 25.23 64.78 24.06Q67.12 22.88 70.06 22.88Q73.97 22.88 76.75 24.51Q79.54 26.14 81.04 29.31Q82.53 32.47 82.53 37.06V61.1H73.57V39.41Q73.57 34.79 72.02 32.48Q70.47 30.16 67.2 30.16Q65.06 30.16 63.53 31.28Q62 32.4 61.17 34.52Q60.34 36.64 60.34 39.67V61.1H52.06V39.67Q52.06 35.09 50.64 32.62Q49.23 30.16 45.8 30.16Q43.66 30.16 42.12 31.28Q40.59 32.4 39.74 34.54Q38.9 36.68 38.9 39.67V61.1Z M90.25 71.6V64.66H95Q96.85 64.66 97.74 64.1Q98.63 63.55 99.12 62.22L100.11 59.62H97.52L84.19 23.72H93.49L102.9 51.24L111.81 23.72H121.11L106.48 65.03Q105.26 68.52 102.98 70.06Q100.7 71.6 96.62 71.6Z M123.5 61.1V23.72H131.6L131.9 32.88L131 32.48Q131.69 29.46 133.26 27.32Q134.84 25.19 137.1 24.03Q139.37 22.88 142.09 22.88Q146.83 22.88 149.78 25.58Q152.73 28.28 153.53 32.96L152.29 32.97Q152.91 29.7 154.46 27.46Q156 25.23 158.34 24.06Q160.68 22.88 163.62 22.88Q167.53 22.88 170.31 24.51Q173.1 26.14 174.6 29.31Q176.09 32.47 176.09 37.06V61.1H167.13V39.41Q167.13 34.79 165.58 32.48Q164.03 30.16 160.76 30.16Q158.62 30.16 157.09 31.28Q155.56 32.4 154.73 34.52Q153.9 36.64 153.9 39.67V61.1H145.62V39.67Q145.62 35.09 144.2 32.62Q142.79 30.16 139.36 30.16Q137.22 30.16 135.68 31.28Q134.15 32.4 133.3 34.54Q132.46 36.68 132.46 39.67V61.1Z M191.63 61.1Q187.51 61.1 185.09 59Q182.67 56.9 182.67 52.25V11.4H191.63V51.34Q191.63 52.8 192.35 53.48Q193.07 54.16 194.41 54.16H197.16V61.1Z M202.85 61.1V22.26Q202.85 17.18 205.66 14.29Q208.47 11.4 214.38 11.4H221.66V18.34H216.03Q213.86 18.34 212.85 19.46Q211.83 20.58 211.83 22.74V61.1ZM197.53 31.62V24.67H221.14V31.62Z M234.23 61.1Q230.11 61.1 227.69 59Q225.27 56.9 225.27 52.25V11.4H234.23V51.34Q234.23 52.8 234.95 53.48Q235.67 54.16 237.01 54.16H239.76V61.1Z M259.19 61.94Q253.66 61.94 249.52 59.53Q245.38 57.12 243.09 52.72Q240.81 48.32 240.81 42.41Q240.81 36.46 243.09 32.09Q245.38 27.72 249.52 25.3Q253.66 22.88 259.19 22.88Q264.72 22.88 268.85 25.3Q272.97 27.72 275.25 32.09Q277.53 36.46 277.53 42.41Q277.53 48.32 275.25 52.72Q272.97 57.12 268.85 59.53Q264.72 61.94 259.19 61.94ZM259.19 54.69Q263.52 54.69 265.89 51.45Q268.27 48.21 268.27 42.41Q268.27 36.64 265.89 33.39Q263.52 30.13 259.19 30.13Q254.87 30.13 252.47 33.39Q250.08 36.64 250.08 42.41Q250.08 48.21 252.47 51.45Q254.87 54.69 259.19 54.69Z M288.56 61.1 277.3 23.72H286.49L293.71 50.96L301.24 23.72H309.05L316.61 50.96L323.88 23.72H333.06L321.81 61.1H312.54L305.15 36.05L297.78 61.1Z" />
            <rect x="29.94" y="77.6" width="167.22" height="7" rx="3.5" fill="#22d3ee" />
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
            Two independent products. One brand.
          </div>
          <div
            style={{
              fontSize: 32,
              color: '#bfdbfe',
              fontWeight: 400,
              maxWidth: 1000,
            }}
          >
            mymlflow Office: AI agents for every department. mymlflow Labs: a complete machine learning and data platform.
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
            On-premise license · Contact sales
          </div>
        </div>
      </div>
    ),
    { ...size },
  );
}
