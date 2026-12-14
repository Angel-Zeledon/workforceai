/** /workspaces/:wsId/labeling: the labeling projects of a workspace, and a form to start one. */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Tags } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dataSourcesApi } from '@/api/endpoints';
import {
  labelingApi,
  type CreateLabelingProject,
  type LabelingModality,
  type LabelingTask,
} from '@/api/labeling';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { Select } from '@/components/ui/Select';

export function Labeling() {
  const { t } = useTranslation('data');
  const { wsId = '' } = useParams();
  const [creating, setCreating] = useState(false);
  const projects = useQuery({ queryKey: ['labeling', wsId], queryFn: () => labelingApi.list(wsId) });
  const list = projects.data ?? [];
  return (
    <div className="space-y-4">
      <PageHeader
        title={t('labeling.title')}
        subtitle={t('labeling.subtitle')}
        primary={{ label: t('labeling.new'), onClick: () => setCreating(true), icon: Tags }}
      />
      {creating ? <CreateForm wsId={wsId} onDone={() => setCreating(false)} /> : null}
      {projects.isLoading ? null : list.length === 0 && !creating ? (
        <EmptyState
          icon={Tags}
          title={t('labeling.emptyTitle')}
          description={t('labeling.emptyBody')}
          action={{ label: t('labeling.new'), onClick: () => setCreating(true) }}
        />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {list.map((p) => (
            <Card key={p.id}>
              <div className="flex items-center justify-between gap-2">
                <Link
                  to={`/workspaces/${wsId}/labeling/${p.id}`}
                  className="font-semibold text-accent-600 hover:underline"
                >
                  {p.name}
                </Link>
                <span className={p.status === 'active' ? 'pill-success' : 'pill-neutral'}>
                  {t(`labeling.status.${p.status}`)}
                </span>
              </div>
              <p className="mt-1 text-xs text-ink-500">
                {t(`labeling.modality.${p.modality}`)} · {t(`labeling.task.${p.task}`)} ·{' '}
                {t('labeling.itemsCount', { count: p.item_count })} · {t(`labeling.role.${p.my_role}`)}
              </p>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

function CreateForm({ wsId, onDone }: { wsId: string; onDone: () => void }) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const nav = useNavigate();
  const options = useQuery({ queryKey: ['labeling-options', wsId], queryFn: () => labelingApi.options(wsId) });
  const sources = useQuery({ queryKey: ['data-sources', wsId], queryFn: () => dataSourcesApi.list(wsId) });
  const [name, setName] = useState('');
  const [sourceId, setSourceId] = useState('');
  const [modality, setModality] = useState<LabelingModality>('text');
  const [task, setTask] = useState<LabelingTask>('classification');
  const [labels, setLabels] = useState('');
  const [instructions, setInstructions] = useState('');
  const [textColumn, setTextColumn] = useState('');
  const [perItem, setPerItem] = useState(1);
  const tasks = options.data?.modalities[modality] ?? [];
  const create = useMutation({
    mutationFn: () => {
      const body: CreateLabelingProject = {
        name,
        data_source_id: sourceId,
        modality,
        task,
        schema: {
          labels: labels
            .split(/[\n,]/)
            .map((s) => s.trim())
            .filter(Boolean)
            .map((n) => ({ name: n })),
          instructions,
        },
        annotators_per_item: perItem,
        consensus: 'unanimous',
        show_suggestions: true,
        ...(modality === 'text' && textColumn ? { text_column: textColumn } : {}),
      };
      return labelingApi.create(wsId, body);
    },
    onSuccess: (p) => {
      void qc.invalidateQueries({ queryKey: ['labeling', wsId] });
      nav(`/workspaces/${wsId}/labeling/${p.id}`);
    },
  });
  const field = 'block w-full rounded-md border border-ink-300 px-2 py-1.5 text-sm dark:bg-ink-900';
  return (
    <Card header={t('labeling.new')}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate();
        }}
      >
        <HelpLabel help="data.lblProjectName" label={t('labeling.form.name')} className="block text-sm">
          
          <input className={field} value={name} onChange={(e) => setName(e.target.value)} required />
        </HelpLabel>
        <div className="text-sm">
          <HelpLabel htmlFor="lb-source" help="data.dataSource">{t('labeling.form.source')}</HelpLabel>
          <Select
            id="lb-source"
            value={sourceId}
            onChange={setSourceId}
            options={[
              { value: '', label: '-' },
              ...(sources.data ?? []).map((s) => ({ value: s.id, label: s.name })),
            ]}
          />
        </div>
        <div className="grid grid-cols-2 gap-3 text-sm">
          <div>
            <HelpLabel htmlFor="lb-modality" help="data.lblModality">{t('labeling.form.modality')}</HelpLabel>
            <Select
              id="lb-modality"
              value={modality}
              onChange={(v) => {
                const m = v as LabelingModality;
                setModality(m);
                setTask(options.data?.modalities[m]?.[0] ?? 'classification');
              }}
              options={(['text', 'tabular', 'image'] as const).map((m) => ({
                value: m,
                label: t(`labeling.modality.${m}`),
              }))}
            />
          </div>
          <div>
            <HelpLabel htmlFor="lb-task" help="data.lblTask">{t('labeling.form.task')}</HelpLabel>
            <Select
              id="lb-task"
              value={task}
              onChange={(v) => setTask(v as LabelingTask)}
              options={tasks.map((k) => ({ value: k, label: t(`labeling.task.${k}`) }))}
            />
          </div>
        </div>
        {modality === 'text' ? (
          <HelpLabel help="data.lblTextColumn" label={t('labeling.form.textColumn')} className="block text-sm">
            
            <input className={field} value={textColumn} onChange={(e) => setTextColumn(e.target.value)} />
          </HelpLabel>
        ) : null}
        <HelpLabel help="data.lblLabels" label={t('labeling.form.labels')} className="block text-sm">
          
          <textarea className={field} rows={3} value={labels} onChange={(e) => setLabels(e.target.value)} />
        </HelpLabel>
        <HelpLabel help="data.lblInstructions" label={t('labeling.form.instructions')} className="block text-sm">
          
          <textarea className={field} rows={2} value={instructions} onChange={(e) => setInstructions(e.target.value)} />
        </HelpLabel>
        <HelpLabel help="data.labelingConsensus" label={t('labeling.form.perItem')} className="block text-sm">
          <input
            type="number"
            min={1}
            max={options.data?.limits.max_annotators_per_item ?? 5}
            className={field}
            value={perItem}
            onChange={(e) => setPerItem(Number(e.target.value) || 1)}
          />
        </HelpLabel>
        {options.data ? (
          <p className="text-xs text-ink-500">
            {t('labeling.form.limit', { count: options.data.limits.max_items })}
          </p>
        ) : null}
        {create.isError ? <p className="text-sm text-red-600">{errorMessage(create.error)}</p> : null}
        <div className="flex gap-2">
          <Button type="submit" variant="primary" disabled={!name || !sourceId || create.isPending}>
            {t('labeling.form.create')}
          </Button>
          <Button onClick={onDone}>{t('labeling.form.cancel')}</Button>
        </div>
      </form>
    </Card>
  );
}
