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
          <path fill="#f8fafc" d="M60 238.3V152.37H78.63L79.31 173.42L77.25 172.51Q78.83 165.56 82.45 160.66Q86.07 155.75 91.28 153.09Q96.5 150.44 102.74 150.44Q113.65 150.44 120.43 156.65Q127.2 162.86 129.03 173.61L126.2 173.64Q127.62 166.11 131.17 160.98Q134.73 155.84 140.11 153.14Q145.48 150.44 152.24 150.44Q161.22 150.44 167.62 154.19Q174.03 157.94 177.47 165.21Q180.92 172.48 180.92 183.04V238.3H160.32V188.45Q160.32 177.83 156.74 172.5Q153.17 167.17 145.67 167.17Q140.75 167.17 137.23 169.75Q133.7 172.32 131.8 177.2Q129.9 182.07 129.9 189.03V238.3H110.85V189.03Q110.85 178.5 107.6 172.84Q104.35 167.17 96.46 167.17Q91.54 167.17 88.02 169.75Q84.49 172.32 82.55 177.25Q80.6 182.17 80.6 189.03V238.3Z M201.19 262.44V246.47H212.1Q216.35 246.47 218.39 245.2Q220.44 243.93 221.56 240.87L223.85 234.89H217.89L187.26 152.37H208.63L230.25 215.64L250.75 152.37H272.12L238.49 247.34Q235.69 255.36 230.45 258.9Q225.2 262.44 215.83 262.44Z M280.14 238.3V152.37H298.77L299.45 173.42L297.39 172.51Q298.97 165.56 302.59 160.66Q306.21 155.75 311.42 153.09Q316.63 150.44 322.88 150.44Q333.79 150.44 340.56 156.65Q347.34 162.86 349.17 173.61L346.34 173.64Q347.76 166.11 351.31 160.98Q354.87 155.84 360.24 153.14Q365.62 150.44 372.38 150.44Q381.36 150.44 387.76 154.19Q394.17 157.94 397.61 165.21Q401.05 172.48 401.05 183.04V238.3H380.45V188.45Q380.45 177.83 376.88 172.5Q373.31 167.17 365.81 167.17Q360.89 167.17 357.36 169.75Q353.84 172.32 351.94 177.2Q350.04 182.07 350.04 189.03V238.3H330.99V189.03Q330.99 178.5 327.74 172.84Q324.49 167.17 316.6 167.17Q311.68 167.17 308.15 169.75Q304.63 172.32 302.68 177.25Q300.74 182.17 300.74 189.03V238.3Z M439.29 238.3Q429.82 238.3 424.26 233.47Q418.69 228.64 418.69 217.96V124.05H439.29V215.87Q439.29 219.21 440.94 220.77Q442.6 222.34 445.69 222.34H452V238.3Z" />
          <path fill="#22d3ee" d="M72.23 387.95V298.68Q72.23 286.99 78.7 280.35Q85.17 273.7 98.75 273.7H115.49V289.66H102.55Q97.56 289.66 95.23 292.24Q92.89 294.81 92.89 299.77V387.95ZM60 320.17V304.21H114.29V320.17Z M146.9 387.95Q137.43 387.95 131.87 383.13Q126.3 378.3 126.3 367.61V273.7H146.9V365.52Q146.9 368.87 148.55 370.43Q150.21 371.99 153.3 371.99H159.61V387.95Z M206.82 389.88Q194.11 389.88 184.58 384.35Q175.06 378.81 169.81 368.69Q164.57 358.57 164.57 344.99Q164.57 331.31 169.81 321.27Q175.06 311.23 184.58 305.66Q194.11 300.09 206.82 300.09Q219.54 300.09 229.01 305.66Q238.49 311.23 243.74 321.27Q248.98 331.31 248.98 344.99Q248.98 358.57 243.74 368.69Q238.49 378.81 229.01 384.35Q219.54 389.88 206.82 389.88ZM206.82 373.21Q216.77 373.21 222.22 365.76Q227.68 358.31 227.68 344.99Q227.68 331.73 222.22 324.25Q216.77 316.76 206.82 316.76Q196.88 316.76 191.37 324.25Q185.87 331.73 185.87 344.99Q185.87 358.31 191.37 365.76Q196.88 373.21 206.82 373.21Z M276.85 387.95 250.98 302.02H272.09L288.7 364.65L306.01 302.02H323.97L341.35 364.65L358.05 302.02H379.17L353.29 387.95H331.99L314.99 330.38L298.06 387.95Z" />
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
