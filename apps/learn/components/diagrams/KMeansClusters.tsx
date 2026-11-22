/**
 * Two panels: k-means on round blobs (centroids marked), and a ring around a
 * blob, where a density-based method follows the shape and k-means cannot.
 * Points are generated deterministically. Used by "Clustering".
 */
function rng(seed: number) {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const CLS = ['fill-accent-500', 'fill-amber-500', 'fill-emerald-600'];

const blobs = (() => {
  const r = rng(7);
  const centers: Array<[number, number]> = [
    [45, 45],
    [140, 50],
    [90, 120],
  ];
  const out: Array<{ x: number; y: number; k: number }> = [];
  centers.forEach(([cx, cy], k) => {
    for (let i = 0; i < 16; i++) {
      out.push({ x: cx + (r() - 0.5) * 44, y: cy + (r() - 0.5) * 36, k });
    }
  });
  return { centers, pts: out };
})();

const ring = (() => {
  const r = rng(11);
  const out: Array<{ x: number; y: number; k: number }> = [];
  for (let i = 0; i < 18; i++) out.push({ x: 90 + (r() - 0.5) * 30, y: 85 + (r() - 0.5) * 30, k: 0 });
  for (let i = 0; i < 34; i++) {
    const a = (i / 34) * Math.PI * 2;
    out.push({ x: 90 + Math.cos(a) * 66 + (r() - 0.5) * 6, y: 85 + Math.sin(a) * 60 + (r() - 0.5) * 6, k: 1 });
  }
  return out;
})();

export default function KMeansClusters({
  leftTitle = 'k-means: round groups',
  rightTitle = 'Density-based: any shape',
  centroidLabel = 'Centroid',
}: {
  leftTitle?: string;
  rightTitle?: string;
  centroidLabel?: string;
}) {
  return (
    <svg viewBox="0 0 480 220" role="img" aria-label={`${leftTitle}. ${rightTitle}`} className="h-auto w-full">
      <g transform="translate(12,24)">
        <text x={0} y={-10} className="fill-ink-700 text-[11px] font-medium">{leftTitle}</text>
        <rect x={0} y={0} width={216} height={170} rx={4} className="fill-white stroke-ink-200" />
        <g transform="translate(14,6)">
          {blobs.pts.map((p, i) => (
            <circle key={i} cx={p.x} cy={p.y} r={3.5} className={CLS[p.k]} />
          ))}
          {blobs.centers.map(([x, y], i) => (
            <path key={i} d={`M${x - 6},${y - 6} L${x + 6},${y + 6} M${x - 6},${y + 6} L${x + 6},${y - 6}`} strokeWidth={2.5} className="stroke-ink-900" />
          ))}
        </g>
        <text x={8} y={164} className="fill-ink-500 text-[10px]">{`x = ${centroidLabel}`}</text>
      </g>
      <g transform="translate(252,24)">
        <text x={0} y={-10} className="fill-ink-700 text-[11px] font-medium">{rightTitle}</text>
        <rect x={0} y={0} width={216} height={170} rx={4} className="fill-white stroke-ink-200" />
        <g transform="translate(18,0)">
          {ring.map((p, i) => (
            <circle key={i} cx={p.x} cy={p.y} r={3.2} className={CLS[p.k]} />
          ))}
        </g>
      </g>
    </svg>
  );
}
