/** Source picker for a panel over a semantic model: the model, then its measures and dimensions. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { semanticApi, type SemanticLevel } from '@/api/semantic';
import type { PanelSemanticSource } from '@/api/dashboardTypes';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';

type Dim = NonNullable<PanelSemanticSource['request']['dimensions']>[number];
const LEVELS: SemanticLevel[] = ['year', 'quarter', 'month', 'day'];
const MAX_DIMS = 3;

const sameDim = (a: Dim, b: Dim) => a.entity === b.entity && a.column === b.column;

export function SemanticSource({
  workspaceId,
  value,
  onChange,
}: {
  workspaceId: string;
  value: PanelSemanticSource | undefined;
  onChange: (next: PanelSemanticSource) => void;
}) {
  const { t } = useTranslation('dashboardsDepth');
  const models = useQuery({ queryKey: ['semantic-models', workspaceId], queryFn: () => semanticApi.list(workspaceId) });
  const modelId = value?.model_id ?? '';
  const model = useQuery({
    queryKey: ['semantic-model', workspaceId, modelId],
    queryFn: () => semanticApi.get(workspaceId, modelId),
    enabled: !!modelId,
  });
  const spec = model.data?.spec;
  const req = value?.request ?? { measures: [] };
  const dims = req.dimensions ?? [];
  const patch = (r: Partial<PanelSemanticSource['request']>) => onChange({ model_id: modelId, request: { ...req, ...r } });

  const toggleMeasure = (key: string) => {
    const next = req.measures.includes(key) ? req.measures.filter((m) => m !== key) : [...req.measures, key];
    patch({ measures: next });
  };
  const toggleDim = (d: Dim) => {
    const has = dims.some((x) => sameDim(x, d));
    const next = has ? dims.filter((x) => !sameDim(x, d)) : [...dims, d].slice(0, MAX_DIMS);
    patch({ dimensions: next.length ? next : undefined });
  };

  return (
    <div className="space-y-3">
      <div>
        <HelpLabel htmlFor="dp-sem-model" help="bidash.semanticModel">
          {t('semantic.model')}
        </HelpLabel>
        <Select
          id="dp-sem-model"
          value={modelId}
          onChange={(v) => onChange({ model_id: v, request: { measures: [] } })}
          options={[{ value: '', label: t('semantic.pickModel') }, ...(models.data?.items ?? []).map((m) => ({ value: m.id, label: m.name }))]}
        />
        {models.isSuccess && models.data.items.length === 0 ? <p className="mt-1 text-xs text-warn-700 dark:text-warn-400">{t('semantic.noModels')}</p> : null}
      </div>

      {spec ? (
        <>
          <fieldset>
            <legend className="flex items-center gap-1 text-sm font-medium">
              {t('semantic.measures')}
              <HelpTip id="bidash.semanticMeasures" />
            </legend>
            <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
              {spec.measures.map((m) => (
                <label key={m.key} className="inline-flex items-center gap-1.5 text-sm" title={m.description ?? undefined}>
                  <input type="checkbox" checked={req.measures.includes(m.key)} onChange={() => toggleMeasure(m.key)} />
                  {m.label || m.key}
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend className="flex items-center gap-1 text-sm font-medium">
              {t('semantic.dimensions')}
              <HelpTip id="bidash.semanticDimensions" />
            </legend>
            <div className="mt-1 space-y-1">
              {spec.entities.flatMap((e) =>
                (e.columns ?? [])
                  .filter((c) => (c.role === 'dimension' || c.role === 'date') && !c.hidden)
                  .map((c) => {
                    const d: Dim = { entity: e.key, column: c.name };
                    const cur = dims.find((x) => sameDim(x, d));
                    return (
                      <div key={`${e.key}.${c.name}`} className="flex flex-wrap items-center gap-2 text-sm">
                        <label className="inline-flex items-center gap-1.5">
                          <input type="checkbox" checked={!!cur} onChange={() => toggleDim(c.role === 'date' ? { ...d, level: 'month' } : d)} />
                          {`${e.label || e.key} / ${c.label || c.name}`}
                        </label>
                        {cur && c.role === 'date' ? (
                          <Select
                            aria-label={t('semantic.level', { column: c.name })}
                            value={cur.level ?? 'month'}
                            onChange={(v) => patch({ dimensions: dims.map((x) => (sameDim(x, d) ? { ...x, level: v } : x)) })}
                            options={LEVELS.map((l) => ({ value: l, label: t(`semantic.levels.${l}`) }))}
                          />
                        ) : null}
                      </div>
                    );
                  }),
              )}
            </div>
            <p className="mt-1 text-xs text-ink-500">{t('semantic.dimensionsHint', { max: MAX_DIMS })}</p>
          </fieldset>
        </>
      ) : null}
      {model.isLoading && modelId ? <p className="text-xs text-ink-500">…</p> : null}
    </div>
  );
}
