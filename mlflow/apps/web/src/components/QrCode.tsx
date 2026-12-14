import { useMemo } from 'react';
import { encodeQr } from '@/lib/qr';

export interface QrCodeProps {
  /** Text to encode (UTF-8, byte mode, level M). */
  value: string;
  /** Accessible name of the image. */
  label: string;
  /** Rendered width and height in CSS pixels. */
  size?: number;
  className?: string;
}

/** Light modules around the symbol, as the spec requires for reliable scanning. */
const QUIET_ZONE = 4;

/**
 * A QR Code drawn as one SVG path (dark modules only, on a white square so
 * it scans in dark mode too). Encoding is our own `lib/qr.ts`.
 */
export function QrCode({ value, label, size = 192, className = '' }: QrCodeProps) {
  const qr = useMemo(() => encodeQr(value), [value]);
  const path = useMemo(() => {
    const parts: string[] = [];
    qr.modules.forEach((row, y) => {
      row.forEach((dark, x) => {
        if (dark) parts.push(`M${x + QUIET_ZONE} ${y + QUIET_ZONE}h1v1h-1z`);
      });
    });
    return parts.join('');
  }, [qr]);
  const extent = qr.size + QUIET_ZONE * 2;
  return (
    <svg
      role="img"
      aria-label={label}
      width={size}
      height={size}
      viewBox={`0 0 ${extent} ${extent}`}
      shapeRendering="crispEdges"
      className={`rounded-md ${className}`}
      data-qr-version={qr.version}
    >
      <rect width={extent} height={extent} fill="#ffffff" />
      <path d={path} fill="#000000" />
    </svg>
  );
}
