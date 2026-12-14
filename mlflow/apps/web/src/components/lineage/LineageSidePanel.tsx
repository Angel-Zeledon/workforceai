import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { entitiesApi, type EntityHit, type EntityNode } from '@/api/entities';
import { Button } from '@/components/ui/Button';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { EntityPicker } from './EntityPicker';
import { GROUP_DOT, MANUAL_RELATIONS, groupOf } from './lineageKinds';
import { ErrorBanner } from '@/components/ui/ErrorBanner';
import { useConfirmAction } from '@/components/useConfirmAction';

export interface LineageSidePanelProps {
  wsId: string;
  kind: string;
  id: string;
  className?: string;
}

const PER_KIND = 5;

/** What an entity came from, what depends on it and the links around it. Any detail page can mount it. */
export function LineageSidePanel({ wsId, kind, id, className = '' }: LineageSidePanelProps) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('entities');
  const qc = useQueryClient();
  const { canWrite } = useWorkspaceAccess(wsId);
  const key = ['entity-lineage', wsId, kind, id];
  const data = useQuery({ queryKey: key, queryFn: () => entitiesApi.lineage(wsId, kind, id), retry: false });
  const kindLabel = (k: string) => t(`kinds.${k}`, { defaultValue: k });
  const relationLabel = (r: string) => t(`relations.${r}`, { defaultValue: r });

  const [direction, setDirection] = useState<'up' | 'down'>('up');
  const [other, setOther] = useState<EntityHit | null>(null);
  const [relation, setRelation] = useState<string>('feeds');
  const [note, setNote] = useState('');
  const refresh = () => void qc.invalidateQueries({ queryKey: key });
  const add = useMutation({
    mutationFn: () => {
      const me = { kind, id };
      const them = { kind: other!.kind, id: other!.id };
      return entitiesApi.createLink(wsId, {
        source: direction === 'up' ? them : me,
        target: direction === 'up' ? me : them,
        relation,
        ...(note.trim() ? { note: note.trim() } : {}),
      });
    },
    onSuccess: () => {
      setOther(null);
      setNote('');
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: (linkId: string) => entitiesApi.deleteLink(wsId, linkId), onSuccess: refresh });

  const renderNode = (n: EntityNode) => {
    const text = n.restricted ? t('panel.restricted') : n.label;
    const flags = n.stale ? ` (${t('panel.stale')})` : '';
    return (
      <li key={`${n.kind}:${n.id}`} className="flex items-center justify-between gap-2 text-sm">
        {n.url && !n.stale ? (
          <Link className="min-w-0 truncate text-accent-700 hover:underline dark:text-accent-400" to={n.url} title={text}>
            {text}
          </Link>
        ) : (
          <span className="min-w-0 truncate text-ink-600 dark:text-ink-300" title={text}>
            {text}
            {flags}
          </span>
        )}
        {n.hops && n.hops > 1 ? (
          <span className="shrink-0 text-xs text-ink-500 dark:text-ink-400">{t('panel.hops', { n: n.hops })}</span>
        ) : null}
      </li>
    );
  };

  const section = (title: string, helpId: 'upstream' | 'downstream', groups: Record<string, EntityNode[]>) => {
    const kinds = Object.keys(groups);
    return (
      <section className="space-y-2" aria-label={title}>
        <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">
          <WithHelp id={`entities.${helpId}`}>{title}</WithHelp>
        </h3>
        {kinds.length === 0 ? (
          <p className="text-sm text-ink-500">—</p>
        ) : (
          kinds.map((k) => {
            const items = groups[k]!;
            return (
              <div key={k}>
                <div className="mb-0.5 flex items-center gap-1.5 text-xs font-medium text-ink-700 dark:text-ink-200">
                  <span className={`h-2 w-2 rounded-full ${GROUP_DOT[groupOf(items[0]?.group)]}`} aria-hidden />
                  {kindLabel(k)} ({items.length})
                </div>
                <ul className="space-y-0.5 pl-3.5">{items.slice(0, PER_KIND).map(renderNode)}</ul>
                {items.length > PER_KIND && (
                  <p className="pl-3.5 text-xs text-ink-500">{t('panel.more', { n: items.length - PER_KIND })}</p>
                )}
              </div>
            );
          })
        )}
      </section>
    );
  };

  const d = data.data;
  const empty = d && Object.keys(d.upstream).length === 0 && Object.keys(d.downstream).length === 0 && d.links.length === 0;

  return (
    <>
      {dialog}
    <aside className={`card space-y-4 ${className}`} aria-label={t('panel.title')}>
      <div className="flex items-center justify-between gap-2">
        <h2 className="h-section">
          <WithHelp id="entities.lineage">{t('panel.title')}</WithHelp>
        </h2>
        <Link
          className="text-xs text-accent-700 hover:underline dark:text-accent-400"
          to={`/workspaces/${wsId}/models?tab=lineage&node=${kind}:${id}`}
        >
          {t('panel.openGraph')}
        </Link>
      </div>

      {data.isLoading && <p className="text-sm text-ink-500">{t('panel.loading')}</p>}
      {data.isError && <ErrorBanner error={data.error} />}

      {d && (
        <>
          <section aria-label={t('panel.impactTitle')} className="space-y-1">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">
              <WithHelp id="entities.impact">{t('panel.impactTitle')}</WithHelp>
            </h3>
            {d.impact.runs + d.impact.model_versions + d.impact.deployments + d.impact.dashboards + d.impact.reports + d.impact.agents === 0 ? (
              <p className="text-sm text-ink-500">{t('panel.impactNone')}</p>
            ) : (
              <>
                <p className="text-sm">
                  {t('panel.impactSummary', {
                    runs: d.impact.runs,
                    models: d.impact.models,
                    deployments: d.impact.deployments,
                    live: d.impact.live_deployments,
                  })}
                </p>
                {d.impact.dashboards + d.impact.reports + d.impact.agents > 0 && (
                  <p className="text-sm">
                    {t('panel.impactExtra', {
                      dashboards: d.impact.dashboards,
                      reports: d.impact.reports,
                      agents: d.impact.agents,
                    })}
                  </p>
                )}
              </>
            )}
          </section>
          {empty ? (
            <div className="space-y-1">
              <p className="text-sm font-medium">{t('panel.empty')}</p>
              <p className="text-xs text-ink-500">{t('panel.emptyHint')}</p>
            </div>
          ) : (
            <>
              {section(t('panel.cameFrom'), 'upstream', d.upstream)}
              {section(t('panel.usedBy'), 'downstream', d.downstream)}
            </>
          )}
          {d.truncated && <p className="text-xs text-ink-500">{t('panel.truncated')}</p>}

          {d.links.length > 0 && (
            <section aria-label={t('panel.linksTitle')} className="space-y-1">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">
                {t('panel.linksTitle')}
              </h3>
              <ul className="space-y-1">
                {d.links.map((l) => (
                  <li key={l.id} className="flex items-center justify-between gap-2 text-sm">
                    <span className="min-w-0 truncate">
                      <span className="text-ink-500">{l.direction === 'up' ? '←' : '→'} {relationLabel(l.relation)} </span>
                      {l.other.url ? (
                        <Link className="text-accent-700 hover:underline dark:text-accent-400" to={l.other.url}>
                          {l.other.label}
                        </Link>
                      ) : (
                        l.other.label
                      )}
                      {l.manual && <span className="pill-neutral ml-1.5">{t('panel.manualBadge')}</span>}
                    </span>
                    {l.manual && canWrite && (
                      <button
                        type="button"
                        className="shrink-0 text-xs text-danger-700 hover:underline dark:text-danger-400"
                        aria-label={t('panel.removeAria', { relation: relationLabel(l.relation), name: l.other.label })}
                        disabled={remove.isPending}
                        onClick={() => ask({ kind: 'remove', onConfirm: () => remove.mutate(l.id) })}
                      >
                        {t('panel.remove')}
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {canWrite && (
            <section aria-label={t('panel.addTitle')} className="space-y-2 border-t border-ink-200 pt-3 dark:border-ink-800">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400">
                <WithHelp id="entities.manualLink">{t('panel.addTitle')}</WithHelp>
              </h3>
              <div>
                <label className="field flex items-center gap-1" htmlFor={`lk-dir-${id}`}>
                  {t('panel.direction')}
                  <HelpTip id="entities.direction" />
                </label>
                <Select
                  id={`lk-dir-${id}`}
                  value={direction}
                  onChange={(v) => setDirection(v === 'down' ? 'down' : 'up')}
                  options={[
                    { value: 'up', label: t('panel.dirUp') },
                    { value: 'down', label: t('panel.dirDown') },
                  ]}
                />
              </div>
              <div>
                <label className="field" htmlFor={`lk-other-${id}`}>
                  {t('panel.other')}
                </label>
                <EntityPicker wsId={wsId} inputId={`lk-other-${id}`} value={other} onChange={setOther} exclude={{ kind, id }} />
              </div>
              <div>
                <label className="field flex items-center gap-1" htmlFor={`lk-rel-${id}`}>
                  {t('panel.relation')}
                  <HelpTip id="entities.relation" />
                </label>
                <Select
                  id={`lk-rel-${id}`}
                  value={relation}
                  onChange={setRelation}
                  options={MANUAL_RELATIONS.map((r) => ({ value: r, label: relationLabel(r) }))}
                />
              </div>
              <div>
                <label className="field flex items-center gap-1" htmlFor={`lk-note-${id}`}>
                  {t('panel.note')}
                  <HelpTip id="entities.note" />
                </label>
                <input
                  id={`lk-note-${id}`}
                  className="input"
                  maxLength={500}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
              </div>
              {add.isError && <ErrorBanner error={add.error} />}
              {add.isSuccess && <p role="status" className="text-sm text-success-700 dark:text-success-400">{t('panel.added')}</p>}
              <Button variant="primary" disabled={!other || add.isPending} onClick={() => add.mutate()}>
                {add.isPending ? t('panel.adding') : t('panel.add')}
              </Button>
            </section>
          )}
        </>
      )}
    </aside>
    </>
  );
}
