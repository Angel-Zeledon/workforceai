/** Versions of an agent (immutable) and a line diff between any two of them. */
import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { agentApi } from '@/api/agentrt';
import { formatDateTime } from '@/i18n/format';
import { HelpTip } from '@/components/ui/HelpTip';
import { diffStats, lineDiff, prettySpec } from './lineDiff';
import { ErrorLine, Field, Th } from './shipCommon';
import { inputCls, rowCls, tableCls, theadCls, useShipT } from './shipHelpers';

const OP_CLS = {
  same: 'text-ink-600 dark:text-ink-300',
  add: 'bg-emerald-50 text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300',
  del: 'bg-rose-50 text-rose-800 dark:bg-rose-500/10 dark:text-rose-300',
} as const;
const OP_MARK = { same: ' ', add: '+', del: '-' } as const;

export function VersionsTab({ wsId, agentId }: { wsId: string; agentId: string }) {
  const tt = useShipT();
  const versions = useQuery({ queryKey: ['agent-versions', wsId, agentId], queryFn: () => agentApi.versions(wsId, agentId) });
  const list = useMemo(() => versions.data ?? [], [versions.data]);
  const [a, setA] = useState<number | null>(null);
  const [b, setB] = useState<number | null>(null);
  const newest = list[0]?.version ?? null;
  const left = a ?? list[1]?.version ?? newest;
  const right = b ?? newest;
  const diff = useMemo(() => {
    const va = list.find((v) => v.version === left);
    const vb = list.find((v) => v.version === right);
    if (!va || !vb) return null;
    return lineDiff(prettySpec(va.spec), prettySpec(vb.spec));
  }, [list, left, right]);
  const stats = diff ? diffStats(diff) : null;
  return (
    <div className="space-y-5">
      <ErrorLine error={versions.error} />
      {list.length > 0 ? (
        <div className="overflow-x-auto">
          <table className={tableCls}>
            <thead className={theadCls}>
              <tr>
                <Th help="workspace.agentVersion">{tt('versions.col.version')}</Th>
                <Th help="workspace.agentShipVersionNote">{tt('versions.col.note')}</Th>
                <Th help="workspace.agentShipColAuthor">{tt('versions.col.author')}</Th>
                <Th help="workspace.agentShipColCreated">{tt('versions.col.date')}</Th>
                <Th help="workspace.agentShipSpecHash">{tt('versions.col.hash')}</Th>
              </tr>
            </thead>
            <tbody>
              {list.map((v) => (
                <tr key={v.id} className={rowCls}>
                  <td className="px-2 py-1.5">{tt('common.versionN', { version: v.version })}</td>
                  <td className="px-2 py-1.5">{v.note || '—'}</td>
                  <td className="px-2 py-1.5 font-mono text-[11.5px]" data-i18n-ignore>
                    {v.created_by ? v.created_by.slice(0, 8) : '—'}
                  </td>
                  <td className="px-2 py-1.5">{formatDateTime(v.created_at)}</td>
                  <td className="px-2 py-1.5 font-mono text-[11.5px]" data-i18n-ignore>
                    {v.spec_hash.slice(0, 12)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {list.length > 0 ? (
        <section className="space-y-2">
          <h3 className="flex items-center gap-1 text-sm font-semibold">
            {tt('versions.compare')} <HelpTip id="workspace.agentShipVersionDiff" />
          </h3>
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-40">
              <Field label={tt('versions.from')} htmlFor="diff-a" help="workspace.agentShipVersionDiff">
                <select id="diff-a" className={inputCls} value={left ?? ''} onChange={(e) => setA(Number(e.target.value))}>
                  {list.map((v) => (
                    <option key={v.version} value={v.version}>
                      {tt('common.versionN', { version: v.version })}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <div className="w-40">
              <Field label={tt('versions.to')} htmlFor="diff-b" help="workspace.agentShipVersionDiff">
                <select id="diff-b" className={inputCls} value={right ?? ''} onChange={(e) => setB(Number(e.target.value))}>
                  {list.map((v) => (
                    <option key={v.version} value={v.version}>
                      {tt('common.versionN', { version: v.version })}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            {stats ? (
              <span className="hint text-[12px]">{tt('versions.stats', { added: stats.added, removed: stats.removed })}</span>
            ) : null}
          </div>
          {diff && stats && stats.added + stats.removed === 0 ? <p className="hint">{tt('versions.same')}</p> : null}
          {diff ? (
            <pre
              data-i18n-ignore
              aria-label={tt('versions.diffLabel')}
              className="max-h-[32rem] overflow-auto rounded border border-ink-200 font-mono text-[11.5px] dark:border-ink-700"
            >
              {diff.map((l, i) => (
                <div key={i} className={`flex ${OP_CLS[l.op]}`}>
                  <span className="w-10 shrink-0 select-none pr-1 text-right text-ink-400">{l.oldNo ?? ''}</span>
                  <span className="w-10 shrink-0 select-none pr-1 text-right text-ink-400">{l.newNo ?? ''}</span>
                  <span className="w-4 shrink-0 select-none">{OP_MARK[l.op]}</span>
                  <span className="whitespace-pre-wrap break-all">{l.text}</span>
                </div>
              ))}
            </pre>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
