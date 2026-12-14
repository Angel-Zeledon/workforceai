/**
 * Settings > Semantic models: tables over data sources, how they relate, named measures
 * (aggregates, governed metrics, formulas with time helpers) and hierarchies, plus a preview
 * that runs a query on the saved model. The spec is plain data; nothing typed here is run as code.
 */
import { AccessButton } from '@/components/access/AccessPanel';
import { useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Boxes, Pencil, Plus, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { askDataApi, dataSourcesApi } from '@/api/endpoints';
import { semanticApi } from '@/api/semantic';
import type {
  SemanticAgg,
  SemanticCardinality,
  SemanticDimension,
  SemanticHierarchy,
  SemanticLevel,
  SemanticMeasure,
  SemanticModel,
  SemanticRelationship,
  SemanticResult,
  SemanticSpec,
} from '@/api/semantic';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { HelpLabel } from '@/components/deploy/HelpLabel';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import type { HelpId } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { formatDecimal } from '@/i18n/format';

type Translate = (key: string, options?: Record<string, unknown>) => string;

// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export const EMPTY_SPEC: SemanticSpec = { entities: [], relationships: [], measures: [], hierarchies: [] };
const AGGS: SemanticAgg[] = ['sum', 'count', 'count_distinct', 'avg', 'min', 'max'];
const CARDS: SemanticCardinality[] = ['many_to_one', 'one_to_many', 'one_to_one'];
const CARD_KEY: Record<SemanticCardinality, string> = { many_to_one: 'manyToOne', one_to_many: 'oneToMany', one_to_one: 'oneToOne' };
const LEVELS: SemanticLevel[] = ['year', 'quarter', 'month', 'day'];

/** A key the server accepts, made from a label. */
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function keyFrom(text: string, taken: string[]): string {
  const base =
    text
      .toLowerCase()
      .normalize('NFD')
      .replace(/[̀-ͯ]/g, '')
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^_+|_+$/g, '')
      .slice(0, 28) || 'item';
  const start = /^[a-z]/.test(base) ? base : `x_${base}`;
  let key = start;
  let n = 2;
  while (taken.includes(key)) key = `${start}_${n++}`;
  return key;
}

/** The measures a preview may pick: all of them; dimensions: every non-hidden column of every entity. */
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function dimensionChoices(spec: SemanticSpec, columns: Record<string, string[]>) {
  const out: Array<{ value: string; label: string; date: boolean }> = [];
  for (const e of spec.entities) {
    for (const c of columns[e.data_source_id] ?? []) {
      out.push({ value: `${e.key}|${c.split('|')[0]}`, label: `${e.label || e.key} / ${c.split('|')[0]}`, date: c.endsWith('|datetime') });
    }
  }
  return out;
}

function Row({ children, onRemove, label }: { children: ReactNode; onRemove: () => void; label: string }) {
  return (
    <div className="flex flex-wrap items-end gap-2 rounded-lg border border-ink-200 p-2 dark:border-ink-700">
      {children}
      <Button variant="ghost" icon={Trash2} aria-label={label} onClick={onRemove}>
        {label}
      </Button>
    </div>
  );
}

function TextField({
  help, label, value, onChange, className = 'min-w-[9rem] flex-1',
}: { help: HelpId; label: string; value: string; onChange: (v: string) => void; className?: string }) {
  return (
    <HelpLabel help={help} label={<span className="field">{label}</span>} className={`${className} space-y-1`}>
      <input className="input w-full" value={value} onChange={(e) => onChange(e.target.value)} />
    </HelpLabel>
  );
}

function SelectField({
  help, label, value, onChange, options, id,
}: {
  help: HelpId; label: string; value: string; onChange: (v: string) => void;
  options: Array<{ value: string; label: string }>; id: string;
}) {
  return (
    <div className="min-w-[9rem] flex-1 space-y-1">
      <div className="flex items-center gap-1">
        <label htmlFor={id} className="field">{label}</label>
        <HelpTip id={help} />
      </div>
      <Select id={id} value={value} onChange={onChange} options={options} />
    </div>
  );
}

interface EditorProps {
  wsId: string;
  model: SemanticModel | null;
  onClose: () => void;
}

function Editor({ wsId, model, onClose }: EditorProps) {
  const { t } = useTranslation('settings');
  const tt = t as unknown as Translate;
  const qc = useQueryClient();
  const [name, setName] = useState(model?.name ?? '');
  const [description, setDescription] = useState(model?.description ?? '');
  const [spec, setSpec] = useState<SemanticSpec>(model?.spec ?? EMPTY_SPEC);
  const [notice, setNotice] = useState<string | null>(null);
  const [savedId, setSavedId] = useState<string | null>(model?.id ?? null);
  const sources = useQuery({ queryKey: ['data-sources', wsId], queryFn: () => dataSourcesApi.list(wsId) });
  const dsIds = useMemo(() => [...new Set(spec.entities.map((e) => e.data_source_id).filter(Boolean))], [spec.entities]);
  const schemas = useQueries({
    queries: dsIds.map((id) => ({ queryKey: ['ask-schema', id], queryFn: () => askDataApi.schema(id), retry: false })),
  });
  const columns: Record<string, string[]> = {};
  dsIds.forEach((id, i) => {
    const d = schemas[i]?.data;
    if (d) columns[id] = d.columns.map((c) => `${c.name}|${c.kind}`);
  });
  const colNames = (entityKey: string): string[] => {
    const e = spec.entities.find((x) => x.key === entityKey);
    return e ? (columns[e.data_source_id] ?? []).map((c) => c.split('|')[0]!) : [];
  };
  const entityOpts = spec.entities.map((e) => ({ value: e.key, label: e.label || e.key }));
  const colOpts = (entityKey: string) => [{ value: '', label: '—' }, ...colNames(entityKey).map((c) => ({ value: c, label: c }))];
  const measureKeys = spec.measures.map((m) => m.key);
  const patch = <K extends keyof SemanticSpec>(k: K, v: SemanticSpec[K]) => setSpec((s) => ({ ...s, [k]: v }));
  const edit = <K extends keyof SemanticSpec>(k: K, i: number, change: Partial<SemanticSpec[K][number]>) =>
    patch(k, (spec[k] as unknown[]).map((x, j) => (j === i ? { ...(x as object), ...change } : x)) as SemanticSpec[K]);
  const drop = <K extends keyof SemanticSpec>(k: K, i: number) =>
    patch(k, (spec[k] as unknown[]).filter((_, j) => j !== i) as SemanticSpec[K]);

  const validate = useMutation({
    mutationFn: () => semanticApi.validate(wsId, spec),
    onSuccess: () => setNotice(t('semantic.validOk')),
  });
  const save = useMutation({
    mutationFn: () =>
      savedId
        ? semanticApi.update(wsId, savedId, { name, description: description || null, spec })
        : semanticApi.create(wsId, { name, description: description || null, spec }),
    onSuccess: (m) => {
      setSavedId(m.id);
      setSpec(m.spec ?? spec);
      setNotice(t('semantic.saved', { version: m.current_version }));
      qc.invalidateQueries({ queryKey: ['semantic', wsId] });
    },
  });
  const imp = useMutation({
    mutationFn: () => semanticApi.importMetrics(wsId, savedId as string),
    onSuccess: (r) => {
      setSpec(r.model.spec ?? spec);
      setNotice(t('semantic.imported', { count: r.added }));
      qc.invalidateQueries({ queryKey: ['semantic', wsId] });
    },
  });
  const err = [validate, save, imp].find((m) => m.isError);

  return (
    <div className="space-y-5">
      <SectionHeader
        title={model ? t('semantic.editTitle', { name: model.name }) : t('semantic.newTitle')}
        description={t('semantic.editorHint')}
        help={<HelpTip id="data.semanticModel" />}
      />
      <Card className="space-y-3 p-4">
        <div className="flex flex-wrap gap-3">
          <TextField help="data.semanticModel" label={t('semantic.name')} value={name} onChange={setName} />
          <TextField help="data.semanticModel" label={t('semantic.description')} value={description} onChange={setDescription} className="min-w-[14rem] flex-[2]" />
        </div>
      </Card>

      <Card className="space-y-3 p-4">
        <h3 className="flex items-center gap-1 text-[14px] font-semibold">{t('semantic.entities')} <HelpTip id="data.semanticEntity" /></h3>
        {spec.entities.map((e, i) => (
          <Row key={i} label={t('semantic.removeRow')} onRemove={() => drop('entities', i)}>
            <TextField help="data.semanticKey" label={t('semantic.key')} value={e.key} onChange={(v) => edit('entities', i, { key: v })} />
            <TextField help="data.semanticEntity" label={t('semantic.label')} value={e.label ?? ''} onChange={(v) => edit('entities', i, { label: v })} />
            <SelectField
              id={`ent-ds-${i}`} help="data.semanticEntity" label={t('semantic.dataSource')} value={e.data_source_id}
              onChange={(v) => edit('entities', i, { data_source_id: v })}
              options={[{ value: '', label: '—' }, ...(sources.data ?? []).map((s) => ({ value: s.id, label: s.name }))]}
            />
          </Row>
        ))}
        <Button icon={Plus} onClick={() => patch('entities', [...spec.entities, { key: keyFrom('table', spec.entities.map((x) => x.key)), data_source_id: '' }])}>
          {t('semantic.addEntity')}
        </Button>
      </Card>

      <Card className="space-y-3 p-4">
        <h3 className="flex items-center gap-1 text-[14px] font-semibold">{t('semantic.relationships')} <HelpTip id="data.semanticRelationship" /></h3>
        {spec.relationships.map((r, i) => (
          <Row key={i} label={t('semantic.removeRow')} onRemove={() => drop('relationships', i)}>
            <SelectField id={`rel-fe-${i}`} help="data.semanticRelationship" label={t('semantic.fromEntity')} value={r.from_entity} onChange={(v) => edit('relationships', i, { from_entity: v, from_column: '' })} options={[{ value: '', label: '—' }, ...entityOpts]} />
            <SelectField id={`rel-fc-${i}`} help="data.semanticKey" label={t('semantic.fromColumn')} value={r.from_column} onChange={(v) => edit('relationships', i, { from_column: v })} options={colOpts(r.from_entity)} />
            <SelectField id={`rel-te-${i}`} help="data.semanticRelationship" label={t('semantic.toEntity')} value={r.to_entity} onChange={(v) => edit('relationships', i, { to_entity: v, to_column: '' })} options={[{ value: '', label: '—' }, ...entityOpts]} />
            <SelectField id={`rel-tc-${i}`} help="data.semanticKey" label={t('semantic.toColumn')} value={r.to_column} onChange={(v) => edit('relationships', i, { to_column: v })} options={colOpts(r.to_entity)} />
            <SelectField id={`rel-card-${i}`} help="data.semanticCardinality" label={t('semantic.cardinality')} value={r.cardinality} onChange={(v) => edit('relationships', i, { cardinality: v as SemanticCardinality })} options={CARDS.map((c) => ({ value: c, label: tt(`semantic.cardinalities.${CARD_KEY[c]}`) }))} />
            <label className="flex items-center gap-1 text-[13px]">
              <input type="checkbox" checked={r.active !== false} onChange={(e) => edit('relationships', i, { active: e.target.checked })} />
              {t('semantic.active')}
              <HelpTip id="data.semanticActive" />
            </label>
          </Row>
        ))}
        <Button
          icon={Plus}
          onClick={() =>
            patch('relationships', [
              ...spec.relationships,
              { id: keyFrom('link', spec.relationships.map((x) => x.id)), from_entity: '', from_column: '', to_entity: '', to_column: '', cardinality: 'many_to_one', active: true } as SemanticRelationship,
            ])
          }
        >
          {t('semantic.addRelationship')}
        </Button>
      </Card>

      <Card className="space-y-3 p-4">
        <h3 className="flex items-center gap-1 text-[14px] font-semibold">{t('semantic.measures')} <HelpTip id="data.semanticMeasure" /></h3>
        {spec.measures.map((m, i) => (
          <Row key={i} label={t('semantic.removeRow')} onRemove={() => drop('measures', i)}>
            <TextField help="data.semanticKey" label={t('semantic.key')} value={m.key} onChange={(v) => edit('measures', i, { key: v })} />
            <TextField help="data.semanticMeasure" label={t('semantic.label')} value={m.label ?? ''} onChange={(v) => edit('measures', i, { label: v })} />
            <SelectField id={`m-kind-${i}`} help="data.semanticMeasure" label={t('semantic.kind')} value={m.kind} onChange={(v) => edit('measures', i, { kind: v as SemanticMeasure['kind'] })} options={(['aggregate', 'formula', 'metric'] as const).map((k) => ({ value: k, label: tt(`semantic.kinds.${k}`) }))} />
            {m.kind !== 'formula' ? (
              <SelectField id={`m-ent-${i}`} help="data.semanticEntity" label={t('semantic.entity')} value={m.entity ?? ''} onChange={(v) => edit('measures', i, { entity: v })} options={[{ value: '', label: '—' }, ...entityOpts]} />
            ) : null}
            {m.kind === 'aggregate' ? (
              <>
                <SelectField id={`m-agg-${i}`} help="data.semanticAggregate" label={t('semantic.agg')} value={m.agg ?? 'sum'} onChange={(v) => edit('measures', i, { agg: v as SemanticAgg })} options={AGGS.map((a) => ({ value: a, label: tt(`semantic.aggs.${a}`) }))} />
                {m.agg === 'count_distinct' ? (
                  <SelectField id={`m-col-${i}`} help="data.semanticAggregate" label={t('semantic.column')} value={m.column ?? ''} onChange={(v) => edit('measures', i, { column: v })} options={colOpts(m.entity ?? '')} />
                ) : m.agg !== 'count' ? (
                  <TextField help="data.semanticAggregate" label={t('semantic.expression')} value={m.expression ?? ''} onChange={(v) => edit('measures', i, { expression: v })} />
                ) : null}
              </>
            ) : null}
            {m.kind === 'metric' ? (
              <TextField help="data.semanticMetricRef" label={t('semantic.metric')} value={m.metric ?? ''} onChange={(v) => edit('measures', i, { metric: v })} />
            ) : null}
            {m.kind === 'formula' ? (
              <TextField help="data.semanticFormula" label={t('semantic.formula')} value={m.formula ?? ''} onChange={(v) => edit('measures', i, { formula: v })} className="min-w-[16rem] flex-[2]" />
            ) : null}
            <SelectField id={`m-unit-${i}`} help="data.semanticUnit" label={t('semantic.unit')} value={m.unit ?? 'other'} onChange={(v) => edit('measures', i, { unit: v as SemanticMeasure['unit'] })} options={(['money', 'count', 'percent', 'other'] as const).map((u) => ({ value: u, label: tt(`semantic.units.${u}`) }))} />
          </Row>
        ))}
        <div className="flex flex-wrap gap-2">
          <Button icon={Plus} onClick={() => patch('measures', [...spec.measures, { key: keyFrom('measure', measureKeys), kind: 'aggregate', agg: 'sum', entity: spec.entities[0]?.key ?? '', unit: 'other' }])}>
            {t('semantic.addMeasure')}
          </Button>
          {savedId ? (
            <span className="inline-flex items-center gap-1">
              <Button disabled={imp.isPending} onClick={() => imp.mutate()}>{t('semantic.importMetrics')}</Button>
              <HelpTip id="data.semanticImport" />
            </span>
          ) : null}
        </div>
      </Card>

      <Card className="space-y-3 p-4">
        <h3 className="flex items-center gap-1 text-[14px] font-semibold">{t('semantic.hierarchies')} <HelpTip id="data.semanticHierarchy" /></h3>
        {spec.hierarchies.map((h, i) => (
          <Row key={i} label={t('semantic.removeRow')} onRemove={() => drop('hierarchies', i)}>
            <TextField help="data.semanticKey" label={t('semantic.key')} value={h.key} onChange={(v) => edit('hierarchies', i, { key: v })} />
            <SelectField id={`h-ent-${i}`} help="data.semanticHierarchy" label={t('semantic.entity')} value={h.entity} onChange={(v) => edit('hierarchies', i, { entity: v })} options={[{ value: '', label: '—' }, ...entityOpts]} />
            <SelectField id={`h-kind-${i}`} help="data.semanticHierarchy" label={t('semantic.kind')} value={h.kind} onChange={(v) => edit('hierarchies', i, { kind: v as SemanticHierarchy['kind'], levels: [] })} options={(['date', 'columns'] as const).map((k) => ({ value: k, label: tt(`semantic.hKinds.${k}`) }))} />
            {h.kind === 'date' ? (
              <>
                <SelectField id={`h-col-${i}`} help="data.semanticHierarchy" label={t('semantic.column')} value={h.column ?? ''} onChange={(v) => edit('hierarchies', i, { column: v })} options={colOpts(h.entity)} />
                <fieldset className="flex flex-wrap items-center gap-2 text-[13px]">
                  <legend className="field inline-flex items-center gap-1">{t('semantic.levels')} <HelpTip id="data.semanticLevel" /></legend>
                  {LEVELS.map((lv) => (
                    <label key={lv} className="flex items-center gap-1">
                      <input
                        type="checkbox"
                        checked={h.levels.includes(lv)}
                        onChange={(e) => edit('hierarchies', i, { levels: LEVELS.filter((x) => (x === lv ? e.target.checked : h.levels.includes(x))) })}
                      />
                      {tt(`semantic.levelNames.${lv}`)}
                    </label>
                  ))}
                </fieldset>
              </>
            ) : (
              <TextField help="data.semanticHierarchy" label={t('semantic.levelColumns')} value={h.levels.join(', ')} onChange={(v) => edit('hierarchies', i, { levels: v.split(',').map((x) => x.trim()).filter(Boolean) })} className="min-w-[16rem] flex-[2]" />
            )}
          </Row>
        ))}
        <Button icon={Plus} onClick={() => patch('hierarchies', [...spec.hierarchies, { key: keyFrom('hierarchy', spec.hierarchies.map((x) => x.key)), entity: spec.entities[0]?.key ?? '', kind: 'date', column: '', levels: ['year', 'month'] }])}>
          {t('semantic.addHierarchy')}
        </Button>
      </Card>

      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={validate.isPending} onClick={() => { setNotice(null); validate.mutate(); }}>{t('semantic.validate')}</Button>
        <Button variant="primary" disabled={save.isPending || !name.trim()} onClick={() => { setNotice(null); save.mutate(); }}>{t('semantic.save')}</Button>
        <Button variant="ghost" onClick={onClose}>{t('semantic.back')}</Button>
      </div>
      {notice ? <p role="status" className="text-[13px] text-emerald-700 dark:text-emerald-400">{notice}</p> : null}
      {err ? <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">{errorMessage(err.error)}</p> : null}

      {savedId ? <Preview wsId={wsId} id={savedId} spec={spec} columns={columns} /> : <p className="text-[13px] text-ink-500">{t('semantic.saveToPreview')}</p>}
    </div>
  );
}

function formatCell(v: string | number | null, col: SemanticResult['columns'][number]): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'number') {
    const d = col.decimals ?? (col.unit === 'percent' ? 1 : Number.isInteger(v) ? 0 : 2);
    const shown = col.unit === 'percent' ? v * 100 : v;
    const s = formatDecimal(shown, d);
    return col.unit === 'percent' ? `${s}%` : col.currency ? `${s} ${col.currency}` : s;
  }
  return v;
}

function Preview({ wsId, id, spec, columns }: { wsId: string; id: string; spec: SemanticSpec; columns: Record<string, string[]> }) {
  const { t } = useTranslation('settings');
  const tt = t as unknown as Translate;
  const [picked, setPicked] = useState<string[]>([]);
  const [dim, setDim] = useState('');
  const [level, setLevel] = useState<SemanticLevel>('month');
  const choices = dimensionChoices(spec, columns);
  const chosen = choices.find((c) => c.value === dim);
  const run = useMutation({
    mutationFn: () => {
      const dimensions: SemanticDimension[] = [];
      if (chosen) {
        const [entity, column] = chosen.value.split('|');
        dimensions.push({ entity, column, ...(chosen.date ? { level } : {}) });
      }
      return semanticApi.query(wsId, id, { measures: picked, dimensions, limit: 200 });
    },
  });
  const res = run.data;
  return (
    <Card className="space-y-3 p-4">
      <h3 className="flex items-center gap-1 text-[14px] font-semibold">{t('semantic.preview')} <HelpTip id="data.semanticPreview" /></h3>
      <fieldset className="flex flex-wrap gap-3 text-[13px]">
        <legend className="field">{t('semantic.pickMeasures')}</legend>
        {spec.measures.map((m) => (
          <label key={m.key} className="flex items-center gap-1">
            <input type="checkbox" checked={picked.includes(m.key)} onChange={(e) => setPicked(e.target.checked ? [...picked, m.key] : picked.filter((k) => k !== m.key))} />
            {m.label || m.key}
          </label>
        ))}
      </fieldset>
      <div className="flex flex-wrap items-end gap-3">
        <SelectField id="prev-dim" help="data.semanticDimension" label={t('semantic.dimension')} value={dim} onChange={setDim} options={[{ value: '', label: t('semantic.noDimension') }, ...choices.map((c) => ({ value: c.value, label: c.label }))]} />
        {chosen?.date ? (
          <SelectField id="prev-level" help="data.semanticLevel" label={t('semantic.period')} value={level} onChange={(v) => setLevel(v as SemanticLevel)} options={LEVELS.map((l) => ({ value: l, label: tt(`semantic.levelNames.${l}`) }))} />
        ) : null}
        <Button variant="primary" disabled={run.isPending || picked.length === 0} onClick={() => run.mutate()}>{t('semantic.run')}</Button>
      </div>
      {run.isError ? <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">{errorMessage(run.error)}</p> : null}
      {res ? (
        <div className="space-y-2">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead>
                <tr>{res.columns.map((c) => <th key={c.key} className="px-2 py-1 font-medium">{c.label}</th>)}</tr>
              </thead>
              <tbody>
                {res.rows.map((r, i) => (
                  <tr key={i} className="border-t border-ink-100 dark:border-ink-800">
                    {r.map((v, j) => <td key={j} className={`px-2 py-1 ${typeof v === 'number' ? 'tabular-nums' : ''}`}>{formatCell(v, res.columns[j]!)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-[12px] text-ink-500 dark:text-ink-400">
            {t('semantic.rowCount', { count: res.row_count })}
            {res.truncated ? ` — ${t('semantic.truncated')}` : ''}
            {res.explain.metrics.length ? ` — ${t('semantic.usedMetrics', { list: res.explain.metrics.map((m) => `${m.name} v${m.version}`).join(', ') })}` : ''}
          </p>
        </div>
      ) : null}
    </Card>
  );
}

export function SemanticModels() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const [editing, setEditing] = useState<{ open: boolean; id: string | null }>({ open: false, id: null });
  const [toRemove, setToRemove] = useState<SemanticModel | null>(null);
  const list = useQuery({ queryKey: ['semantic', wsId], queryFn: () => semanticApi.list(wsId) });
  const detail = useQuery({
    queryKey: ['semantic', wsId, editing.id],
    queryFn: () => semanticApi.get(wsId, editing.id as string),
    enabled: editing.open && editing.id !== null,
  });
  const remove = useMutation({
    mutationFn: (id: string) => semanticApi.remove(wsId, id),
    onSuccess: () => {
      setToRemove(null);
      qc.invalidateQueries({ queryKey: ['semantic', wsId] });
    },
  });
  const items = list.data?.items ?? [];
  const canWrite = list.data?.can_write ?? false;

  if (editing.open && (editing.id === null || detail.data)) {
    return <Editor key={editing.id ?? 'new'} wsId={wsId} model={detail.data ?? null} onClose={() => setEditing({ open: false, id: null })} />;
  }
  return (
    <div className="space-y-5">
      <SectionHeader title={t('semantic.title')} description={t('semantic.subtitle')} help={<HelpTip id="data.semanticModel" />} />
      {canWrite ? (
        <Button variant="primary" icon={Plus} onClick={() => setEditing({ open: true, id: null })}>{t('semantic.new')}</Button>
      ) : list.isSuccess ? (
        <p className="text-[13px] text-ink-500">{t('semantic.viewerNote')}</p>
      ) : null}
      {list.data?.max_models != null ? <p className="text-[12px] text-ink-500">{t('semantic.cap', { count: list.data.max_models })}</p> : null}
      {list.isSuccess && items.length === 0 ? (
        <EmptyState icon={Boxes} title={t('semantic.emptyTitle')} description={t('semantic.emptyBody')} />
      ) : (
        <ul className="space-y-3" aria-label={t('semantic.listAria')}>
          {items.map((m) => (
            <li key={m.id}>
              <Card className="space-y-2 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{m.name}</h3>
                  <span className="pill-neutral">{t('semantic.version', { version: m.current_version })}</span>
                </div>
                {m.description ? <p className="text-[13px] text-ink-700 dark:text-ink-200">{m.description}</p> : null}
                <p className="text-[12px] text-ink-500 dark:text-ink-400">
                  {t('semantic.counts', { entities: m.counts.entities, relationships: m.counts.relationships, measures: m.counts.measures })}
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button icon={Pencil} onClick={() => setEditing({ open: true, id: m.id })}>{canWrite ? t('semantic.edit') : t('semantic.open')}</Button>
                  <AccessButton wsId={wsId} kind="semantic_model" resourceId={m.id} />
                  {canWrite ? <Button variant="ghost" icon={Trash2} onClick={() => setToRemove(m)}>{t('semantic.remove')}</Button> : null}
                </div>
              </Card>
            </li>
          ))}
        </ul>
      )}
      <ConfirmDialog
        open={toRemove !== null}
        title={t('semantic.removeTitle')}
        body={t('semantic.removeBody', { name: toRemove?.name ?? '' })}
        confirmLabel={t('semantic.remove')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => toRemove && remove.mutate(toRemove.id)}
        onClose={() => setToRemove(null)}
      />
    </div>
  );
}
