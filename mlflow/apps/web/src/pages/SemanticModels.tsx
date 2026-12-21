/**
 * Settings > Semantic models: tables over data sources, how they relate, named measures
 * (aggregates, governed metrics, formulas with time helpers) and hierarchies, plus a preview
 * that runs a query on the saved model. The spec is plain data; nothing typed here is run as code.
 */
import { AccessButton } from '@/components/access/AccessPanel';
import { useMemo, useState } from 'react';
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Boxes, Pencil, Plus, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { askDataApi, dataSourcesApi } from '@/api/endpoints';
import type { AskSchema } from '@/api/askTypes';
import { semanticApi } from '@/api/semantic';
import type {
  SemanticCardinality,
  SemanticHierarchy,
  SemanticLevel,
  SemanticQuery,
  SemanticModel,
  SemanticRelationship,
  SemanticSpec,
} from '@/api/semantic';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { AskInWords } from '@/components/semantic/AskInWords';
import { ColumnRolesEditor } from '@/components/semantic/ColumnRolesEditor';
import { MeasureEditor } from '@/components/semantic/MeasureEditor';
import { ResultView } from '@/components/semantic/ResultView';
import { Row, SelectField, TextField } from '@/components/semantic/fields';
import { joinRequest, splitRequest, LEVELS_LIST, type BuilderState } from '@/components/semantic/semanticEditor';
import { ListInput } from '@/components/ui/DraftInputs';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { DesktopHint } from '@/components/ui/DesktopHint';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

type Translate = (key: string, options?: Record<string, unknown>) => string;

// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export const EMPTY_SPEC: SemanticSpec = { entities: [], relationships: [], measures: [], hierarchies: [] };
const CARDS: SemanticCardinality[] = ['many_to_one', 'one_to_many', 'one_to_one'];
const CARD_KEY: Record<SemanticCardinality, string> = { many_to_one: 'manyToOne', one_to_many: 'oneToMany', one_to_one: 'oneToOne' };
const LEVELS: SemanticLevel[] = LEVELS_LIST;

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
  // A request proposed by the question box, copied into the preview builder (never saved).
  const [incoming, setIncoming] = useState<{ req: SemanticQuery; n: number } | null>(null);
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
  const schemaById: Record<string, AskSchema | undefined> = {};
  dsIds.forEach((id, i) => {
    schemaById[id] = schemas[i]?.data;
  });
  const vocab = useQuery({ queryKey: ['semantic-vocabulary'], queryFn: () => semanticApi.vocabulary(), staleTime: 300_000, retry: false });
  const roles = vocab.data?.roles;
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
    // The same check as the "Check" button runs first, so a refused spec shows its coded message and nothing is saved.
    mutationFn: async () => {
      await semanticApi.validate(wsId, spec);
      return savedId
        ? semanticApi.update(wsId, savedId, { name, description: description || null, spec })
        : semanticApi.create(wsId, { name, description: description || null, spec });
    },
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
      <DesktopHint id="semantic-model" />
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
          <div key={i} className="space-y-2">
          <Row label={t('semantic.removeRow')} onRemove={() => drop('entities', i)}>
            <TextField help="data.semanticKey" label={t('semantic.key')} value={e.key} onChange={(v) => edit('entities', i, { key: v })} />
            <TextField help="data.semanticEntity" label={t('semantic.label')} value={e.label ?? ''} onChange={(v) => edit('entities', i, { label: v })} />
            <SelectField
              id={`ent-ds-${i}`} help="data.semanticEntity" label={t('semantic.dataSource')} value={e.data_source_id}
              onChange={(v) => edit('entities', i, { data_source_id: v })}
              options={[{ value: '', label: '—' }, ...(sources.data ?? []).map((s) => ({ value: s.id, label: s.name }))]}
            />
          </Row>
            <ColumnRolesEditor
              entity={e}
              schema={(schemaById[e.data_source_id]?.columns ?? []).map((c) => ({ name: c.name, kind: c.kind }))}
              roles={roles}
              onChange={(next) => edit('entities', i, next)}
            />
          </div>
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
          <MeasureEditor
            key={i}
            index={i}
            measure={m}
            entities={spec.entities}
            schemaOf={(dsId) => schemaById[dsId]}
            onChange={(change) => edit('measures', i, change)}
            onRemove={() => drop('measures', i)}
          />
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
              <HelpLabel help="data.semanticHierarchy" label={<span className="field">{t('semantic.levelColumns')}</span>} className="min-w-[16rem] flex-[2] space-y-1">
                <ListInput className="input w-full" value={h.levels} onChange={(levels) => edit('hierarchies', i, { levels })} />
              </HelpLabel>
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
      {err ? <ErrorBanner error={err.error} /> : null}

      {savedId ? (
        <>
          <AskInWords wsId={wsId} id={savedId} onOpenInBuilder={(req) => setIncoming((cur) => ({ req, n: (cur?.n ?? 0) + 1 }))} />
          <Preview key={incoming?.n ?? 0} wsId={wsId} id={savedId} spec={spec} columns={columns} initial={incoming?.req} />
        </>
      ) : (
        <p className="text-[13px] text-ink-500">{t('semantic.saveToPreview')}</p>
      )}
    </div>
  );
}

function Preview({ wsId, id, spec, columns, initial }: { wsId: string; id: string; spec: SemanticSpec; columns: Record<string, string[]>; initial?: SemanticQuery }) {
  const { t } = useTranslation('settings');
  const tt = t as unknown as Translate;
  const start = useMemo<BuilderState>(() => splitRequest(initial ?? { measures: [] }), [initial]);
  const [picked, setPicked] = useState<string[]>(start.picked);
  const [dim, setDim] = useState(start.dim);
  const [level, setLevel] = useState<SemanticLevel>(start.level);
  const [rest, setRest] = useState(start.rest);
  const choices = dimensionChoices(spec, columns);
  const chosen = choices.find((c) => c.value === dim);
  const hasRest = rest.dimensions.length + rest.filters.length + rest.order.length > 0;
  const run = useMutation({
    mutationFn: () => semanticApi.query(wsId, id, joinRequest({ picked, dim: chosen ? dim : '', level, rest }, !!chosen?.date)),
  });
  const res = run.data;
  return (
    <Card className="space-y-3 p-4">
      <h3 className="flex items-center gap-1 text-[14px] font-semibold">{t('semantic.preview')} <HelpTip id="data.semanticPreview" /></h3>
      {initial ? <p role="status" className="text-[13px] text-ink-600 dark:text-ink-300">{t('semantic.ask.loaded')}</p> : null}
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
      {hasRest ? (
        <p className="flex flex-wrap items-center gap-2 text-[12px] text-ink-600 dark:text-ink-300" data-testid="builder-extras">
          {t('semantic.ask.extras', { dims: rest.dimensions.length, filters: rest.filters.length, order: rest.order.length })}
          <Button variant="ghost" onClick={() => setRest({ ...rest, dimensions: [], filters: [], order: [] })}>{t('semantic.ask.clearExtras')}</Button>
        </p>
      ) : null}
      {run.isError ? <ErrorBanner error={run.error} /> : null}
      {res ? <ResultView res={res} /> : null}
    </Card>
  );
}

export function SemanticModels() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const [search] = useSearchParams();
  const deepModel = search.get('model');
  const [editing, setEditing] = useState<{ open: boolean; id: string | null }>(() => ({ open: !!deepModel, id: deepModel }));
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
