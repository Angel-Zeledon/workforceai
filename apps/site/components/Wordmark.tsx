import type { SVGProps } from 'react';

/** Outlined "mlflow" glyphs (Geist SemiBold) in a 512x512 tile: no font dependency, crisp at any size. */
const GLYPHS =
  'M69.52 292V194.02H141.97V292ZM74.07 287.03H137.42V198.99H74.07ZM75.18 289.65 72.28 285.65 136.31 196.37 139.21 200.37ZM136.31 289.65 72.28 200.37 75.18 196.37 139.21 285.65Z M133.52 292V194.02H205.97V292ZM138.07 287.03H201.42V198.99H138.07ZM139.18 289.65 136.28 285.65 200.31 196.37 203.21 200.37ZM200.31 289.65 136.28 200.37 139.18 196.37 203.21 285.65Z M197.52 292V194.02H269.97V292ZM202.07 287.03H265.42V198.99H202.07ZM203.18 289.65 200.28 285.65 264.31 196.37 267.21 200.37ZM264.31 289.65 200.28 200.37 203.18 196.37 267.21 285.65Z M261.52 292V194.02H333.97V292ZM266.07 287.03H329.42V198.99H266.07ZM267.18 289.65 264.28 285.65 328.31 196.37 331.21 200.37ZM328.31 289.65 264.28 200.37 267.18 196.37 331.21 285.65Z M325.52 292V194.02H397.97V292ZM330.07 287.03H393.42V198.99H330.07ZM331.18 289.65 328.28 285.65 392.31 196.37 395.21 200.37ZM392.31 289.65 328.28 200.37 331.18 196.37 395.21 285.65Z M389.52 292V194.02H461.97V292ZM394.07 287.03H457.42V198.99H394.07ZM395.18 289.65 392.28 285.65 456.31 196.37 459.21 200.37ZM456.31 289.65 392.28 200.37 395.18 196.37 459.21 285.65Z';

/** Brand tile (navy rounded square, outlined "mlflow", cyan bar under "ml"). Inline SVG. */
export function Wordmark({
  size = 32,
  className = '',
  ...rest
}: { size?: number } & Omit<SVGProps<SVGSVGElement>, 'width' | 'height'>) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 512 512"
      width={size}
      height={size}
      role="img"
      aria-label="mlflow"
      className={className}
      {...rest}
    >
      <rect width="512" height="512" rx="113" fill="#0f1e45" />
      <path fill="#f8fafc" d={GLYPHS} />
      <rect x="69.5" y="336" width="136.5" height="18" rx="9" fill="#22d3ee" />
    </svg>
  );
}
