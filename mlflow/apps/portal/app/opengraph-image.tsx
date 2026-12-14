/** Static Open Graph card for the portal, prerendered at build time. */
import { ImageResponse } from 'next/og';

export const dynamic = 'force-static';
export const alt = 'mymlflow: Office and Labs';
export const size = { width: 1200, height: 630 };
export const contentType = 'image/png';

export default async function OgImage() {
  return new ImageResponse(
    (
      <div style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'center', padding: 80, background: '#0f1e45', color: '#f8fafc' }}>
        <div style={{ fontSize: 40, color: '#22d3ee', fontWeight: 600 }}>mymlflow</div>
        <div style={{ fontSize: 76, fontWeight: 600, marginTop: 24, lineHeight: 1.1 }}>Office and Labs</div>
        <div style={{ fontSize: 34, marginTop: 28, color: '#cbd5e1' }}>AI agents for every department. Machine learning and data.</div>
      </div>
    ),
    size,
  );
}
