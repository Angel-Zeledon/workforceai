/** Renders the blocks of a science result: table, scalars, plot, heatmap, equation, text, molecule. */
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { EquationBlock, Label, MoleculeBlock, ResultBlock, ScienceResult, ScalarsBlock, TableBlock, TextBlock } from '@/api/science';
import { CopyButton } from './CopyButton';
import { HeatmapChart } from './HeatmapChart';
import { fmtNum, langOf, loc, type Lang } from './localized';
import { sanitizeMathML, sanitizeSvg } from './mathml';
import { PlotChart } from './PlotChart';

const BLOCK = 'space-y-2';
const H3 = 'text-sm font-semibold text-ink-800 dark:text-ink-100';

function csvCell(v: string): string {
  return /[",\n\r]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

/** Plain CSV of a table block (numbers keep full precision). */
// eslint-disable-next-line react-refresh/only-export-components
export function tableToCsv(b: TableBlock, lang: Lang): string {
  const cell = (v: unknown) => csvCell(typeof v === 'number' ? String(v) : v == null ? '' : typeof v === 'object' ? loc(v as Label, lang) : String(v));
  return [b.columns.map((c) => csvCell(loc(c, lang))).join(','), ...b.rows.map((r) => r.map(cell).join(','))].join('\n');
}

function TableView({ b, lang }: { b: TableBlock; lang: Lang }) {
  const { t } = useTranslation('science');
  const title = loc(b.title, lang);
  const note = loc(b.note, lang);
  return (
    <section className={BLOCK} data-testid="block-table">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {title ? <h3 className={H3}>{title}</h3> : <span />}
        <CopyButton text={() => tableToCsv(b, lang)} label={t('result.copyCsv')} />
      </div>
      <div className="max-h-96 overflow-auto rounded-lg border border-ink-200 dark:border-ink-800">
        <table className="w-full text-xs">
          <thead className="sticky top-0 bg-ink-50 text-ink-600 dark:bg-ink-900 dark:text-ink-300">
            <tr>
              {b.columns.map((c, i) => (
                <th key={i} scope="col" className="whitespace-nowrap px-3 py-1.5 text-left font-medium">
                  {loc(c, lang)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {b.rows.map((r, ri) => (
              <tr key={ri} className="border-t border-ink-100 dark:border-ink-800">
                {r.map((v, ci) => (
                  <td key={ci} className={`whitespace-nowrap px-3 py-1 ${typeof v === 'number' ? 'text-right tabular-nums' : ''}`}>
                    {typeof v === 'object' && v !== null ? loc(v as Label, lang) : fmtNum(v)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {b.truncated ? <p className="text-xs text-amber-700 dark:text-amber-400">{t('result.truncated', { rows: b.rows.length })}</p> : null}
      {note ? <p className="text-xs text-ink-500 dark:text-ink-400">{note}</p> : null}
    </section>
  );
}

function ScalarsView({ b, lang }: { b: ScalarsBlock; lang: Lang }) {
  const title = loc(b.title, lang);
  return (
    <section className={BLOCK} data-testid="block-scalars">
      {title ? <h3 className={H3}>{title}</h3> : null}
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
        {b.items.map((it, i) => (
          <div key={i} className="rounded-lg border border-ink-200 px-3 py-2 dark:border-ink-800">
            <dt className="text-[11px] text-ink-500 dark:text-ink-400">{loc(it.label, lang)}</dt>
            <dd className="mt-0.5 text-sm font-semibold tabular-nums">
              {fmtNum(it.value)}
              {it.unit ? <span className="ml-1 text-xs font-normal text-ink-500 dark:text-ink-400">{it.unit}</span> : null}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function EquationView({ b, lang }: { b: EquationBlock; lang: Lang }) {
  const { t } = useTranslation('science');
  const html = useMemo(() => sanitizeMathML(b.mathml), [b.mathml]);
  const label = loc(b.label, lang);
  return (
    <section className={BLOCK} data-testid="block-equation">
      {label ? <h3 className={H3}>{label}</h3> : null}
      {html ? (
        <div className="overflow-x-auto py-1 text-base" data-testid="equation-mathml" dangerouslySetInnerHTML={{ __html: html }} />
      ) : (
        <pre className="overflow-x-auto rounded-lg bg-ink-50 p-3 font-mono text-xs dark:bg-ink-900" data-testid="equation-latex">
          <code>{b.latex}</code>
        </pre>
      )}
      <CopyButton text={b.latex} label={t('result.copyLatex')} />
    </section>
  );
}

function MoleculeView({ b, lang }: { b: MoleculeBlock; lang: Lang }) {
  const { t } = useTranslation('science');
  const svg = useMemo(() => sanitizeSvg(b.svg), [b.svg]);
  const label = loc(b.label, lang);
  return (
    <section className={BLOCK} data-testid="block-molecule">
      {label ? <h3 className={H3}>{label}</h3> : null}
      {svg ? (
        <div role="img" aria-label={t('result.moleculeAlt', { smiles: b.smiles })} className="inline-block max-w-full overflow-auto rounded-lg border border-ink-200 bg-white p-2 [&_svg]:h-auto [&_svg]:max-w-full" dangerouslySetInnerHTML={{ __html: svg }} />
      ) : null}
      <p className="font-mono text-xs text-ink-600 dark:text-ink-300">{b.smiles}</p>
    </section>
  );
}

function TextView({ b, lang }: { b: TextBlock; lang: Lang }) {
  return (
    <p className="whitespace-pre-wrap text-sm text-ink-700 dark:text-ink-200" data-testid="block-text">
      {loc(b.text, lang)}
    </p>
  );
}

export function BlockView({ block, lang }: { block: ResultBlock; lang: Lang }) {
  switch (block.type) {
    case 'table':
      return <TableView b={block} lang={lang} />;
    case 'scalars':
      return <ScalarsView b={block} lang={lang} />;
    case 'plot':
      return (
        <section className={BLOCK} data-testid="block-plot">
          {loc(block.title, lang) ? <h3 className={H3}>{loc(block.title, lang)}</h3> : null}
          <PlotChart block={block} />
        </section>
      );
    case 'heatmap':
      return (
        <section className={BLOCK} data-testid="block-heatmap">
          {loc(block.title, lang) ? <h3 className={H3}>{loc(block.title, lang)}</h3> : null}
          <HeatmapChart block={block} />
        </section>
      );
    case 'equation':
      return <EquationView b={block} lang={lang} />;
    case 'molecule':
      return <MoleculeView b={block} lang={lang} />;
    case 'text':
      return <TextView b={block} lang={lang} />;
    default:
      return null;
  }
}

export function ResultView({ result }: { result: ScienceResult }) {
  const { t, i18n } = useTranslation('science');
  const lang = langOf(i18n.language);
  const metrics = Object.entries(result.metrics ?? {});
  return (
    <div className="space-y-5" data-testid="science-result">
      {result.warnings?.length ? (
        <div role="status" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-200">
          <p className="font-semibold">{t('result.warnings')}</p>
          <ul className="mt-1 list-disc pl-5">
            {result.warnings.map((w, i) => (
              <li key={i}>{loc(w, lang)}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {result.blocks.length === 0 ? <p className="text-sm text-ink-500 dark:text-ink-400">{t('result.noBlocks')}</p> : null}
      {result.blocks.map((b, i) => (
        <BlockView key={i} block={b} lang={lang} />
      ))}
      {metrics.length ? (
        <section className={BLOCK} data-testid="block-metrics">
          <h3 className={H3}>{t('result.metrics')}</h3>
          <dl className="flex flex-wrap gap-x-5 gap-y-1 text-xs">
            {metrics.map(([k, v]) => (
              <div key={k} className="inline-flex gap-1.5">
                <dt className="font-mono text-ink-500 dark:text-ink-400">{k}</dt>
                <dd className="tabular-nums">{fmtNum(v)}</dd>
              </div>
            ))}
          </dl>
        </section>
      ) : null}
    </div>
  );
}
