import { useQuery } from '@tanstack/react-query';
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useSearchParams } from 'react-router-dom';
import { errorMessage } from '@/api/client';
import { ENTITY_GROUPS, entitiesApi, type EntityGroup, type EntityHit, type GraphNode } from '@/api/entities';
import { Button } from '@/components/ui/Button';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Pagination } from '@/components/ui/Pagination';
import { Select } from '@/components/ui/Select';
import { clampPage, paginate } from '@/components/ui/paginate';
import { EntityPicker } from './EntityPicker';
import { LineageGraph } from './LineageGraph';
import { LineageSidePanel } from './LineageSidePanel';
import { GROUP_DOT, groupOf } from './lineageKinds';
import { keyOf } from './lineageLayout';

const MAX_NODES = 250;

function parseNode(param: string | null): { kind: string; id: string } | null {
  if (!param) return null;
  const at = param.indexOf(':');
  return at > 0 && at < param.length - 1 ? { kind: param.slice(0, at), id: param.slice(at + 1) } : null;
}

/** The lineage graph of a workspace (or the neighbourhood of one item) with a side panel for the focus. */
export function LineageExplorer({ wsId }: { wsId: string }) {
  const { t } = useTranslation('entities');
  const [params, setParams] = useSearchParams();
  const root = parseNode(params.get('node'));
  const [direction, setDirection] = useState<'up' | 'down' | 'both'>('both');
  const [depth, setDepth] = useState(4);
  const [hidden, setHidden] = useState<ReadonlySet<EntityGroup>>(new Set());
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [page, setPage] = useState(0);
  const [picked, setPicked] = useState<EntityHit | null>(null);

  const setRoot = (next: { kind: string; id: string } | null) => {
    const p = new URLSearchParams(params);
    if (next) p.set('node', `${next.kind}:${next.id}`);
    else p.delete('node');
    setParams(p, { replace: true });
    setSelected(null);
    setPage(0);
  };

  const graph = useQuery({
    queryKey: ['lineage-graph', wsId, root?.kind, root?.id, direction, depth],
    queryFn: () => entitiesApi.graph(wsId, root, { direction, depth }),
    enabled: !!wsId,
    retry: false,
  });
  const kindLabel = (k: string) => t(`kinds.${k}`, { defaultValue: k });
  const relationLabel = (r: string) => t(`relations.${r}`, { defaultValue: r });

  const view = useMemo(() => {
    const all = graph.data?.nodes ?? [];
    const edges = graph.data?.edges ?? [];
    const visible = all.filter((n) => !hidden.has(groupOf(n.group)));
    const degree = new Map<string, number>();
    for (const e of edges) {
      degree.set(keyOf(e.source), (degree.get(keyOf(e.source)) ?? 0) + 1);
      degree.set(keyOf(e.target), (degree.get(keyOf(e.target)) ?? 0) + 1);
    }
    const connected = visible.filter((n) => degree.has(keyOf(n)));
    const kept = [...connected].sort((a, b) => (degree.get(keyOf(b)) ?? 0) - (degree.get(keyOf(a)) ?? 0)).slice(0, MAX_NODES);
    const keep = new Set(kept.map(keyOf));
    return {
      nodes: kept,
      edges: edges.filter((e) => keep.has(keyOf(e.source)) && keep.has(keyOf(e.target))),
      total: connected.length,
    };
  }, [graph.data, hidden]);

  const byKey = useMemo(() => new Map((graph.data?.nodes ?? []).map((n) => [keyOf(n), n])), [graph.data]);
  const nameOf = (r: { kind: string; id: string }) => byKey.get(keyOf(r))?.label ?? `${kindLabel(r.kind)} ${r.id.slice(0, 8)}`;
  const rootName = root ? nameOf(root) : '';
  const notFound = root && graph.isError;
  const edgesPage = clampPage(page, view.edges.length);
  const toggle = (g: EntityGroup) =>
    setHidden((cur) => {
      const next = new Set(cur);
      if (next.has(g)) next.delete(g);
      else next.add(g);
      return next;
    });

  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-500">
        <WithHelp id="entities.lineage">
          {root ? t('explorer.subtitleFocus', { name: rootName }) : t('explorer.subtitleAll')}
        </WithHelp>
      </p>

      <div className="flex flex-wrap items-end gap-3">
        <div className="w-72 max-w-full">
          <label className="field flex items-center gap-1" htmlFor="lineage-pick">
            {t('explorer.pick')}
            <HelpTip id="entities.search" />
          </label>
          <EntityPicker
            wsId={wsId}
            inputId="lineage-pick"
            value={picked}
            onChange={(h) => {
              setPicked(h);
              if (h) setRoot({ kind: h.kind, id: h.id });
            }}
          />
        </div>
        <div>
          <label className="field flex items-center gap-1" htmlFor="lineage-dir">
            {t('explorer.direction')}
            <HelpTip id="entities.graphDirection" />
          </label>
          <Select
            id="lineage-dir"
            className="w-40"
            value={direction}
            onChange={(v) => setDirection(v === 'up' || v === 'down' ? v : 'both')}
            options={[
              { value: 'both', label: t('explorer.directionBoth') },
              { value: 'up', label: t('explorer.directionUp') },
              { value: 'down', label: t('explorer.directionDown') },
            ]}
          />
        </div>
        <div>
          <label className="field flex items-center gap-1" htmlFor="lineage-depth">
            {t('explorer.depth')}
            <HelpTip id="entities.depth" />
          </label>
          <Select
            id="lineage-depth"
            className="w-24"
            value={String(depth)}
            onChange={(v) => setDepth(Number(v) || 4)}
            options={[1, 2, 3, 4, 6, 8, 12].map((n) => ({ value: String(n), label: String(n) }))}
          />
        </div>
        {root && (
          <Button
            onClick={() => {
              setPicked(null);
              setRoot(null);
            }}
          >
            {t('explorer.clearFocus')}
          </Button>
        )}
      </div>

      <fieldset className="flex flex-wrap items-center gap-3">
        <legend className="sr-only">{t('explorer.groups')}</legend>
        <span className="flex items-center gap-1 text-xs font-medium text-ink-600 dark:text-ink-300">
          {t('explorer.groups')}
          <HelpTip id="entities.groups" />
        </span>
        {ENTITY_GROUPS.map((g) => (
          <label key={g} className="inline-flex items-center gap-1.5 text-xs">
            <input type="checkbox" checked={!hidden.has(g)} onChange={() => toggle(g)} />
            <span className={`h-2 w-2 rounded-full ${GROUP_DOT[g]}`} aria-hidden />
            {t(`groups.${g}`)}
          </label>
        ))}
      </fieldset>

      {graph.isLoading && <div className="card text-sm text-ink-500">{t('explorer.loading')}</div>}
      {notFound && (
        <div className="card space-y-2" role="status">
          <p className="text-sm">{t('explorer.notFound')}</p>
          <p className="text-xs text-ink-500">{errorMessage(graph.error)}</p>
        </div>
      )}
      {graph.data && view.nodes.length === 0 && !notFound && (
        <div className="rounded-xl border border-dashed border-ink-300 p-10 text-center dark:border-ink-700">
          <h2 className="text-base font-semibold">{t('explorer.emptyTitle')}</h2>
          <p className="mt-1 text-sm text-ink-500">{t('explorer.emptyBody')}</p>
        </div>
      )}

      <div className={root ? 'grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]' : ''}>
        {graph.data && view.nodes.length > 0 && (
          <div className="space-y-2">
            {view.total > view.nodes.length && (
              <p className="text-xs text-ink-500">{t('explorer.tooBig', { shown: view.nodes.length, total: view.total })}</p>
            )}
            {graph.data.truncated && <p className="text-xs text-ink-500">{t('explorer.capped')}</p>}
            <div className="card max-h-[60vh] overflow-auto p-0">
              <LineageGraph
                nodes={view.nodes}
                edges={view.edges}
                root={root}
                selected={selected}
                onSelect={setSelected}
              />
            </div>
            <p className="text-xs text-ink-500">{t('explorer.legend')}</p>
            {selected && (
              <section className="card space-y-2" aria-label={t('explorer.selected')}>
                <h2 className="h-section">{t('explorer.selected')}</h2>
                <p className="text-sm">
                  <span className="text-ink-500">{kindLabel(selected.kind)}: </span>
                  <span className="font-medium">{selected.restricted ? '—' : selected.label}</span>
                </p>
                {selected.stale && (
                  <p className="flex items-center gap-1 text-xs text-ink-500">
                    <WithHelp id="entities.stale">{t('panel.stale')}</WithHelp>
                  </p>
                )}
                {selected.restricted && (
                  <p className="flex items-center gap-1 text-xs text-ink-500">
                    <WithHelp id="entities.restricted">{t('panel.restricted')}</WithHelp>
                  </p>
                )}
                <div className="flex flex-wrap gap-2">
                  {selected.url && !selected.stale ? (
                    <Link className="btn-secondary text-xs" to={selected.url}>
                      {t('explorer.openPage')}
                    </Link>
                  ) : (
                    <span className="text-xs text-ink-500">{t('explorer.noPage')}</span>
                  )}
                  {!selected.restricted && (
                    <Button
                      onClick={() => {
                        setPicked(null);
                        setRoot({ kind: selected.kind, id: selected.id });
                      }}
                    >
                      {t('explorer.focusHere')}
                    </Button>
                  )}
                </div>
              </section>
            )}
          </div>
        )}
        {root && <LineageSidePanel wsId={wsId} kind={root.kind} id={root.id} />}
      </div>

      {graph.data && view.edges.length > 0 && (
        <section>
          <h2 className="h-section mb-2">{t('explorer.edgesTitle', { total: view.edges.length })}</h2>
          <div className="card overflow-hidden p-0">
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="border-b border-ink-200 bg-white text-ink-500 dark:border-ink-800 dark:bg-ink-900">
                  <tr>
                    <th scope="col" className="px-3 py-1.5 text-left font-medium">{t('explorer.colFrom')}</th>
                    <th scope="col" className="px-3 py-1.5 text-left font-medium">{t('explorer.colRelation')}</th>
                    <th scope="col" className="px-3 py-1.5 text-left font-medium">{t('explorer.colTo')}</th>
                  </tr>
                </thead>
                <tbody>
                  {paginate(view.edges, edgesPage).map((e) => (
                    <tr key={`${keyOf(e.source)}>${keyOf(e.target)}>${e.relation}`} className="border-t border-ink-200 dark:border-ink-800">
                      <td className="px-3 py-1.5">
                        {nameOf(e.source)} <span className="text-ink-500">({kindLabel(e.source.kind)})</span>
                      </td>
                      <td className="px-3 py-1.5">
                        <span className="pill-neutral">{relationLabel(e.relation)}</span>
                      </td>
                      <td className="px-3 py-1.5">
                        {nameOf(e.target)} <span className="text-ink-500">({kindLabel(e.target.kind)})</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          <Pagination page={edgesPage} total={view.edges.length} onPage={setPage} className="mt-3" />
        </section>
      )}
    </div>
  );
}
