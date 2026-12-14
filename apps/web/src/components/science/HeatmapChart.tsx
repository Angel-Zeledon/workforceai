/** SVG grid of colored cells with a color-scale legend. */
import { useTranslation } from 'react-i18next';
import type { HeatmapBlock } from '@/api/science';
import { ChartTextAlternative } from '@/components/ChartTextAlternative';
import { colorAt } from './chartMath';
import { fmtNum, langOf, loc } from './localized';

const W = 640;
const H = 340;
const M = { l: 64, r: 70, t: 12, b: 44 };

export function HeatmapChart({ block }: { block: HeatmapBlock }) {
  const { t, i18n } = useTranslation('science');
  const lang = langOf(i18n.language);
  const z = block.z;
  const rows = z.length;
  const cols = rows ? Math.max(...z.map((r) => r.length)) : 0;
  const title = loc(block.title, lang) || t('plot.untitled');
  const finite = z.flat().filter((v) => Number.isFinite(v));
  if (rows === 0 || cols === 0 || finite.length === 0) return <p className="text-sm text-ink-500 dark:text-ink-400">{t('plot.empty')}</p>;
  const lo = Math.min(...finite);
  const hi = Math.max(...finite);
  const span = hi - lo || 1;
  const cw = (W - M.l - M.r) / cols;
  const ch = (H - M.t - M.b) / rows;
  const labelEvery = (n: number) => Math.max(1, Math.ceil(n / 8));
  const xLabel = loc(block.x_label, lang);
  const yLabel = loc(block.y_label, lang);
  const small = rows * cols <= 2500;
  // Row 0 is drawn at the bottom so the y axis grows upwards like a plot.
  const rowY = (r: number) => M.t + (rows - 1 - r) * ch;

  return (
    <ChartTextAlternative data={[{ type: 'heatmap', z }]} layout={{ title }} title={title} className="text-ink-600 dark:text-ink-300">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full max-w-3xl" role="presentation" data-testid="science-heatmap">
        {z.map((row, r) =>
          row.map((v, c) => (
            <rect key={`${r}-${c}`} x={M.l + c * cw} y={rowY(r)} width={cw + 0.5} height={ch + 0.5} fill={Number.isFinite(v) ? colorAt((v - lo) / span) : 'transparent'}>
              {small ? <title>{`${fmtNum(block.x[c] ?? c)}, ${fmtNum(block.y[r] ?? r)}: ${fmtNum(v)}`}</title> : null}
            </rect>
          )),
        )}
        {block.x.map((v, c) =>
          c % labelEvery(cols) === 0 ? (
            <text key={`x${c}`} x={M.l + (c + 0.5) * cw} y={H - M.b + 14} textAnchor="middle" fontSize={10} fill="currentColor">
              {fmtNum(v)}
            </text>
          ) : null,
        )}
        {block.y.map((v, r) =>
          r % labelEvery(rows) === 0 ? (
            <text key={`y${r}`} x={M.l - 6} y={rowY(r) + ch / 2} textAnchor="end" dominantBaseline="middle" fontSize={10} fill="currentColor">
              {fmtNum(v)}
            </text>
          ) : null,
        )}
        {xLabel ? (
          <text x={(M.l + W - M.r) / 2} y={H - 6} textAnchor="middle" fontSize={11} fill="currentColor">
            {xLabel}
          </text>
        ) : null}
        {yLabel ? (
          <text transform={`translate(12 ${(M.t + H - M.b) / 2}) rotate(-90)`} textAnchor="middle" fontSize={11} fill="currentColor">
            {yLabel}
          </text>
        ) : null}
        <defs>
          <linearGradient id="sci-hm-scale" x1="0" x2="0" y1="1" y2="0">
            {[0, 0.25, 0.5, 0.75, 1].map((s) => (
              <stop key={s} offset={s} stopColor={colorAt(s)} />
            ))}
          </linearGradient>
        </defs>
        <g data-testid="heatmap-legend">
          <rect x={W - M.r + 16} y={M.t} width={12} height={H - M.t - M.b} fill="url(#sci-hm-scale)" />
          <text x={W - M.r + 32} y={M.t + 8} fontSize={10} fill="currentColor">
            {fmtNum(hi)}
          </text>
          <text x={W - M.r + 32} y={H - M.b} fontSize={10} fill="currentColor">
            {fmtNum(lo)}
          </text>
        </g>
      </svg>
    </ChartTextAlternative>
  );
}
