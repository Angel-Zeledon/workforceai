import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QrCode } from './QrCode';
import { encodeQr } from '@/lib/qr';

describe('<QrCode>', () => {
  it('renders an accessible SVG with a quiet zone and one rect per dark module', () => {
    const value = 'otpauth://totp/mymlflow:ada?secret=JBSWY3DPEHPK3PXP&issuer=mymlflow';
    render(<QrCode value={value} label="Scan me" size={160} />);
    const svg = screen.getByRole('img', { name: 'Scan me' });
    const qr = encodeQr(value);
    expect(svg.getAttribute('viewBox')).toBe(`0 0 ${qr.size + 8} ${qr.size + 8}`);
    expect(svg.getAttribute('width')).toBe('160');
    expect(svg.getAttribute('data-qr-version')).toBe(String(qr.version));
    const d = svg.querySelector('path')!.getAttribute('d')!;
    const dark = qr.modules.flat().filter(Boolean).length;
    expect(d.match(/M/g)).toHaveLength(dark);
    // The top-left finder starts at the quiet-zone corner.
    expect(d.startsWith('M4 4h1v1h-1z')).toBe(true);
  });
});
