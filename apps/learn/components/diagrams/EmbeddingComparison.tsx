/**
 * The same three groups in a linear projection (PCA: groups keep their
 * relative layout, may overlap) and in a non-linear embedding (t-SNE style:
 * tight islands whose gaps and sizes are not trustworthy). Illustrative.
 * Used by "Dimensionality reduction for exploration".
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

function make(centers: Array<[number, number]>, spread: number, seed: number) {
  const r = rng(seed);
  const pts: Array<{ x: number; y: number; k: number }> = [];
  centers.forEach(([cx, cy], k) => {
    for (let i = 0; i < 18; i++) pts.push({ x: cx + (r() - 0.5) * spread, y: cy + (r() - 0.5) * spread, k });
  });
  return pts;
}

const PCA = make([[80, 70], [112, 86], [140, 60]], 56, 3);
const TSNE = make([[44, 40], [150, 52], [96, 124]], 30, 5);

export default function EmbeddingComparison({
  leftTitle = 'PCA (linear)',
  rightTitle = 't-SNE (non-linear)',
  leftNote = 'Groups can overlap; distances are meaningful',
  rightNote = 'Islands are tidy; gaps and sizes are not',
}: {
  leftTitle?: string;
  rightTitle?: string;
  leftNote?: string;
  rightNote?: string;
}) {
  return (
    <svg viewBox="0 0 480 230" role="img" aria-label={`${leftTitle}: ${leftNote}. ${rightTitle}: ${rightNote}`} className="h-auto w-full">
      {[
        { x: 12, t: leftTitle, n: leftNote, pts: PCA },
        { x: 252, t: rightTitle, n: rightNote, pts: TSNE },
      ].map((p, i) => (
        <g key={i} transform={`translate(${p.x},24)`}>
          <text x={0} y={-10} className="fill-ink-700 text-[11px] font-medium">{p.t}</text>
          <rect x={0} y={0} width={216} height={160} rx={4} className="fill-white stroke-ink-200" />
          <g transform="translate(20,6)">
            {p.pts.map((q, j) => (
              <circle key={j} cx={q.x} cy={q.y} r={3.4} className={CLS[q.k]} />
            ))}
          </g>
          <text x={0} y={178} className="fill-ink-500 text-[10px]">{p.n}</text>
        </g>
      ))}
    </svg>
  );
}
