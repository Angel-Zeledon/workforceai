/**
 * Pipeline management dialogs + templates gallery for the Pipeline Studio
 * list: duplicate (optionally onto another dataset), save as template,
 * delete, and create-from-template.
 */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { LayoutTemplate, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import {
  dataSourcesApi,
  datasetsApi,
  pipelineSpecsApi,
  pipelineTemplatesApi,
} from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Select } from '@/components/ui/Select';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import type { PipelineSpecRead, PipelineTemplate } from '@/api/types';
import { WithHelp } from '@/components/ui/HelpTip';

/** Latest Dataset snapshot id for a data source, refreshing if none. */
async function resolveDatasetId(dataSourceId: string, failMessage: string): Promise<string> {
  let datasets = await datasetsApi.list(dataSourceId);
  if (datasets.length === 0) {
    await datasetsApi.refresh(dataSourceId);
    datasets = await datasetsApi.list(dataSourceId);
  }
  const dataset = datasets[datasets.length - 1];
  if (!dataset) throw new Error(failMessage);
  return dataset.id;
}

function DialogFooter({
  onClose,
  onSubmit,
  disabled,
  pending,
  label,
  pendingLabel,
  danger,
}: {
  onClose: () => void;
  onSubmit: () => void;
  disabled?: boolean;
  pending: boolean;
  label: string;
  pendingLabel: string;
  danger?: boolean;
}) {
  const { t } = useTranslation('studio');
  return (
    <div className="flex w-full items-center justify-end gap-2">
      <Button onClick={onClose} data-dialog-close>
        {t('actions.cancel', { ns: 'common' })}
      </Button>
      <Button
        variant="primary"
        className={danger ? '!border-red-600 !bg-red-600 hover:!bg-red-700' : ''}
        disabled={disabled || pending}
        onClick={onSubmit}
      >
        {pending ? pendingLabel : label}
      </Button>
    </div>
  );
}

/** Dataset picker: "same dataset" (empty value) or another CSV data source. */
function DataSourceSelect({
  wsId,
  open,
  value,
  onChange,
  emptyLabel,
  id,
  except,
}: {
  wsId: string;
  open: boolean;
  value: string;
  onChange: (v: string) => void;
  emptyLabel: string;
  id: string;
  /** Data source left out (the one in use). */
  except?: string;
}) {
  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: open && !!wsId,
  });
  const csvs = (sources.data ?? []).filter((d) => d.kind === 'csv_upload' && d.id !== except);
  return (
    <Select
      id={id}
      value={value}
      onChange={onChange}
      options={[
        { value: '', label: emptyLabel },
        ...csvs.map((d) => ({ value: d.id, label: d.name })),
      ]}
    />
  );
}

export function DuplicateDialog({
  spec,
  wsId,
  projectId,
  onClose,
  otherDataset = false,
  unsaved = false,
  onCreated,
}: {
  spec: PipelineSpecRead | null;
  wsId: string;
  projectId: string;
  onClose: () => void;
  /** The copy is made to use another dataset: one must be chosen. */
  otherDataset?: boolean;
  /** There are edits on screen that the copy will not have. */
  unsaved?: boolean;
  onCreated?: (created: PipelineSpecRead) => void;
}) {
  const { t } = useTranslation('studio');
  const qc = useQueryClient();
  const [name, setName] = useState('');
  const [dataSourceId, setDataSourceId] = useState('');
  const [target, setTarget] = useState('');
  const open = spec !== null;
  const dup = useMutation({
    mutationFn: async () => {
      const dataset_id = dataSourceId
        ? await resolveDatasetId(dataSourceId, t('management.snapshotError'))
        : null;
      return pipelineSpecsApi.clone(spec!.id, {
        name: name.trim() || null,
        dataset_id,
        ...(target.trim() ? { target_column: target.trim() } : {}),
      });
    },
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: ['pipeline-specs', projectId] });
      qc.invalidateQueries({ queryKey: ['experiments', projectId] });
      onClose();
      onCreated?.(created);
    },
  });
  const { reset } = dup;
  useEffect(() => {
    if (spec) {
      setName('');
      setDataSourceId('');
      setTarget('');
      reset();
    }
  }, [spec, reset]);
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={otherDataset ? t('dataStage.change') : t('management.duplicateTitle')}
      description={
        otherDataset && spec
          ? t('dataStage.changeBody', { version: spec.version })
          : t('management.duplicateBody')
      }
      footer={
        <DialogFooter
          onClose={onClose}
          onSubmit={() => dup.mutate()}
          pending={dup.isPending}
          disabled={otherDataset && !dataSourceId}
          label={otherDataset ? t('dataStage.changeSubmit') : t('management.duplicateSubmit')}
          pendingLabel={t('management.duplicateSubmitting')}
        />
      }
    >
      <div className="space-y-4">
        <div>
          <HelpLabel htmlFor="dup-name" help="studio.pmName">
            {t('fields.name', { ns: 'common' })}
          </HelpLabel>
          <input
            id="dup-name"
            className="input"
            value={name}
            maxLength={100}
            onChange={(e) => setName(e.target.value)}
            placeholder={spec ? t('management.copyName', { name: spec.name }) : ''}
          />
        </div>
        <div>
          <HelpLabel htmlFor="dup-dataset" help="studio.pmDataset">
            {t('management.datasetLabel')}
          </HelpLabel>
          <DataSourceSelect
            id="dup-dataset"
            wsId={wsId}
            open={open}
            value={dataSourceId}
            onChange={setDataSourceId}
            emptyLabel={otherDataset ? t('dataStage.chooseDataset') : t('management.sameDataset')}
            except={otherDataset ? (spec?.data_source_id ?? undefined) : undefined}
          />
        </div>
        {otherDataset && unsaved && (
          <p role="note" className="text-[13px] text-warn-700 dark:text-warn-400">
            {t('dataStage.changeUnsaved')}
          </p>
        )}
        <div>
          <HelpLabel htmlFor="dup-target" help="studio.pmTargetOptional">
            {t('management.targetOptionalLabel')}
          </HelpLabel>
          <input
            id="dup-target"
            className="input"
            value={target}
            maxLength={128}
            onChange={(e) => setTarget(e.target.value)}
            placeholder={t('management.keepTargetPlaceholder')}
          />
        </div>
        {dup.error && <p className="error">{errorMessage(dup.error)}</p>}
      </div>
    </Dialog>
  );
}

export function SaveTemplateDialog({
  spec,
  wsId,
  onClose,
}: {
  spec: PipelineSpecRead | null;
  wsId: string;
  onClose: () => void;
}) {
  const { t } = useTranslation('studio');
  const qc = useQueryClient();
  const [name, setName] = useState('');
  const save = useMutation({
    mutationFn: () => pipelineSpecsApi.saveAsTemplate(spec!.id, { name: name.trim() || null }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['pipeline-templates', wsId] });
      onClose();
    },
  });
  const { reset } = save;
  useEffect(() => {
    if (spec) {
      setName('');
      reset();
    }
  }, [spec, reset]);
  return (
    <Dialog
      open={spec !== null}
      onClose={onClose}
      title={t('management.saveTemplateTitle')}
      description={t('management.saveTemplateBody')}
      footer={
        <DialogFooter
          onClose={onClose}
          onSubmit={() => save.mutate()}
          pending={save.isPending}
          label={t('management.saveTemplateSubmit')}
          pendingLabel={t('states.saving', { ns: 'common' })}
        />
      }
    >
      <div className="space-y-4">
        <div>
          <HelpLabel htmlFor="tpl-name" help="studio.pmTemplateName">
            {t('management.templateNameLabel')}
          </HelpLabel>
          <input
            id="tpl-name"
            className="input"
            value={name}
            maxLength={128}
            onChange={(e) => setName(e.target.value)}
            placeholder={spec?.name ?? ''}
          />
        </div>
        {save.error && <p className="error">{errorMessage(save.error)}</p>}
      </div>
    </Dialog>
  );
}

export function DeleteDialog({
  spec,
  projectId,
  onClose,
}: {
  spec: PipelineSpecRead | null;
  projectId: string;
  onClose: () => void;
}) {
  const { t } = useTranslation('studio');
  const qc = useQueryClient();
  const del = useMutation({
    mutationFn: () => pipelineSpecsApi.remove(spec!.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['pipeline-specs', projectId] });
      onClose();
    },
  });
  const { reset } = del;
  useEffect(() => {
    if (spec) reset();
  }, [spec, reset]);
  return (
    <Dialog
      open={spec !== null}
      onClose={onClose}
      title={t('management.deleteTitle')}
      description={spec ? t('management.deleteBody', { name: spec.name }) : undefined}
      footer={
        <DialogFooter
          onClose={onClose}
          onSubmit={() => del.mutate()}
          pending={del.isPending}
          label={t('actions.delete', { ns: 'common' })}
          pendingLabel={t('management.deleting')}
          danger
        />
      }
    >
      {del.error ? <p className="error">{errorMessage(del.error)}</p> : null}
    </Dialog>
  );
}

function DeleteTemplateDialog({
  template,
  wsId,
  onClose,
}: {
  template: PipelineTemplate | null;
  wsId: string;
  onClose: () => void;
}) {
  const { t } = useTranslation('studio');
  const qc = useQueryClient();
  const remove = useMutation({
    mutationFn: () => pipelineTemplatesApi.remove(template!.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['pipeline-templates', wsId] });
      onClose();
    },
  });
  const { reset } = remove;
  useEffect(() => {
    if (template) reset();
  }, [template, reset]);
  return (
    <Dialog
      open={template !== null}
      onClose={onClose}
      title={t('management.deleteTemplateTitle')}
      description={template ? t('management.deleteTemplateBody', { name: template.name }) : undefined}
      footer={
        <DialogFooter
          onClose={onClose}
          onSubmit={() => remove.mutate()}
          pending={remove.isPending}
          label={t('management.deleteTemplateTitle')}
          pendingLabel={t('management.deleting')}
          danger
        />
      }
    >
      {remove.error ? <p className="error">{errorMessage(remove.error)}</p> : null}
    </Dialog>
  );
}

function UseTemplateDialog({
  template,
  wsId,
  projectId,
  onClose,
  onCreated,
}: {
  template: PipelineTemplate | null;
  wsId: string;
  projectId: string;
  onClose: () => void;
  onCreated: (specId: string) => void;
}) {
  const { t } = useTranslation('studio');
  const [name, setName] = useState('');
  const [dataSourceId, setDataSourceId] = useState('');
  const [target, setTarget] = useState('');
  const needsTarget = template?.task === 'classification' || template?.task === 'regression';
  const create = useMutation({
    mutationFn: async () => {
      const dataset_id = dataSourceId
        ? await resolveDatasetId(dataSourceId, t('management.snapshotError'))
        : null;
      return pipelineTemplatesApi.createPipeline(template!.id, {
        project_id: projectId,
        name: name.trim(),
        dataset_id,
        target_column: needsTarget && target.trim() ? target.trim() : null,
      });
    },
    onSuccess: (spec) => onCreated(spec.id),
  });
  const { reset } = create;
  useEffect(() => {
    if (template) {
      setName(template.name);
      setDataSourceId('');
      setTarget('');
      reset();
    }
  }, [template, reset]);
  const targetMissing = needsTarget && dataSourceId !== '' && target.trim() === '';
  return (
    <Dialog
      open={template !== null}
      onClose={onClose}
      title={template ? t('management.useTemplateNamed', { name: template.name }) : t('management.useTemplate')}
      description={t('management.useTemplateBody')}
      footer={
        <DialogFooter
          onClose={onClose}
          onSubmit={() => create.mutate()}
          disabled={name.trim() === '' || targetMissing}
          pending={create.isPending}
          label={t('management.createPipeline')}
          pendingLabel={t('management.creating')}
        />
      }
    >
      <div className="space-y-4">
        <div>
          <HelpLabel htmlFor="use-tpl-name" help="studio.pmName">
            {t('fields.name', { ns: 'common' })}
          </HelpLabel>
          <input
            id="use-tpl-name"
            className="input"
            value={name}
            maxLength={100}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div>
          <HelpLabel htmlFor="use-tpl-dataset" help="studio.pmDataset">
            {t('management.datasetLabel')}
          </HelpLabel>
          <DataSourceSelect
            id="use-tpl-dataset"
            wsId={wsId}
            open={template !== null}
            value={dataSourceId}
            onChange={setDataSourceId}
            emptyLabel={t('management.noDatasetYet')}
          />
        </div>
        {needsTarget && dataSourceId && (
          <div>
            <HelpLabel htmlFor="use-tpl-target" help="studio.pmTarget">
              {t('management.targetLabel')}
            </HelpLabel>
            <input
              id="use-tpl-target"
              className="input"
              value={target}
              maxLength={128}
              onChange={(e) => setTarget(e.target.value)}
              placeholder={t('management.targetPlaceholder')}
            />
          </div>
        )}
        {create.error && <p className="error">{errorMessage(create.error)}</p>}
      </div>
    </Dialog>
  );
}

export function TemplatesGallery({
  wsId,
  projectId,
  onCreated,
}: {
  wsId: string;
  projectId: string;
  onCreated: (specId: string) => void;
}) {
  const { t } = useTranslation('studio');
  const templates = useQuery({
    queryKey: ['pipeline-templates', wsId],
    queryFn: () => pipelineTemplatesApi.list(wsId),
    enabled: !!wsId,
  });
  const [using, setUsing] = useState<PipelineTemplate | null>(null);
  const [deleting, setDeleting] = useState<PipelineTemplate | null>(null);
  // Deleting a workspace template is refused for read-only workspace roles.
  const { canWrite } = useWorkspaceAccess(wsId);

  if (!templates.data) return null;
  return (
    <section aria-label={t('management.templatesAria')} className="space-y-3">
      <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">
        <WithHelp id="studio.pipelineTemplate">{t('management.templatesTitle')}</WithHelp>
      </h2>
      {templates.data.length === 0 ? (
        <p className="rounded-xl border border-dashed border-ink-300 p-4 text-sm text-ink-500 dark:text-ink-400 dark:border-ink-700">
          {t('management.templatesEmpty')}
        </p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {templates.data.map((tpl) => (
            <Card key={tpl.id}>
              <div className="flex items-start gap-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent-50 text-accent-600 dark:bg-ink-800">
                  <LayoutTemplate className="h-4 w-4" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-ink-900 dark:text-ink-50">
                    {tpl.name}
                  </p>
                  <p className="mt-0.5 text-xs text-ink-500 dark:text-ink-400">
                    {t('management.templateMeta', {
                      task: t(`tasks.${tpl.task}`, { defaultValue: tpl.task }),
                      count: tpl.steps.length,
                    })}
                  </p>
                </div>
                {canWrite && (
                  <Button
                    variant="ghost"
                    icon={Trash2}
                    aria-label={t('management.deleteTemplateAria', { name: tpl.name })}
                    title={t('management.deleteTemplateTitle')}
                    onClick={() => setDeleting(tpl)}
                  />
                )}
              </div>
              <Button variant="primary" className="mt-3 w-full" onClick={() => setUsing(tpl)}>
                {t('management.useTemplate')}
              </Button>
            </Card>
          ))}
        </div>
      )}
      <UseTemplateDialog
        template={using}
        wsId={wsId}
        projectId={projectId}
        onClose={() => setUsing(null)}
        onCreated={(id) => {
          setUsing(null);
          onCreated(id);
        }}
      />
      <DeleteTemplateDialog template={deleting} wsId={wsId} onClose={() => setDeleting(null)} />
    </section>
  );
}
