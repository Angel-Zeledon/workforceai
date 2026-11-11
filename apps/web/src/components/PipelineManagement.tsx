/**
 * Pipeline management dialogs + templates gallery for the Pipeline Studio
 * list: duplicate (optionally onto another dataset), save as template,
 * delete, and create-from-template.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LayoutTemplate, Trash2 } from "lucide-react";
import {
  dataSourcesApi,
  datasetsApi,
  pipelineSpecsApi,
  pipelineTemplatesApi,
} from "@/api/endpoints";
import { errorMessage } from "@/api/client";
import { Dialog } from "@/components/Dialog";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Select } from "@/components/ui/Select";
import type { PipelineSpecRead, PipelineTemplate } from "@/api/types";

/** Latest Dataset snapshot id for a data source, refreshing if none. */
async function resolveDatasetId(dataSourceId: string): Promise<string> {
  let datasets = await datasetsApi.list(dataSourceId);
  if (datasets.length === 0) {
    await datasetsApi.refresh(dataSourceId);
    datasets = await datasetsApi.list(dataSourceId);
  }
  const dataset = datasets[datasets.length - 1];
  if (!dataset) throw new Error("Could not snapshot this data source.");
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
  return (
    <div className="flex w-full items-center justify-end gap-2">
      <Button onClick={onClose} data-dialog-close>
        Cancel
      </Button>
      <Button
        variant="primary"
        className={
          danger ? "!border-red-600 !bg-red-600 hover:!bg-red-700" : ""
        }
        disabled={disabled || pending}
        onClick={onSubmit}
      >
        {pending ? pendingLabel : label}
      </Button>
    </div>
  );
}

/** Dataset picker: "same dataset" (empty) or another CSV data source. */
function DataSourceSelect({
  wsId,
  open,
  value,
  onChange,
  allowSame,
  id,
}: {
  wsId: string;
  open: boolean;
  value: string;
  onChange: (v: string) => void;
  allowSame: boolean;
  id: string;
}) {
  const sources = useQuery({
    queryKey: ["data-sources", wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: open && !!wsId,
  });
  const csvs = (sources.data ?? []).filter((d) => d.kind === "csv_upload");
  return (
    <Select
      id={id}
      value={value}
      onChange={onChange}
      options={[
        {
          value: "",
          label: allowSame ? "Same dataset as the original" : "No dataset yet",
        },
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
}: {
  spec: PipelineSpecRead | null;
  wsId: string;
  projectId: string;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [dataSourceId, setDataSourceId] = useState("");
  const open = spec !== null;
  const dup = useMutation({
    mutationFn: async () => {
      const dataset_id = dataSourceId
        ? await resolveDatasetId(dataSourceId)
        : null;
      return pipelineSpecsApi.clone(spec!.id, {
        name: name.trim() || null,
        dataset_id,
      });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["pipeline-specs", projectId] });
      qc.invalidateQueries({ queryKey: ["experiments", projectId] });
      setName("");
      setDataSourceId("");
      onClose();
    },
  });
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Duplicate pipeline"
      description="Creates an independent copy with its own version history. Pick another dataset to re-use the recipe there; column references are re-checked."
      footer={
        <DialogFooter
          onClose={onClose}
          onSubmit={() => dup.mutate()}
          pending={dup.isPending}
          label="Duplicate"
          pendingLabel="Duplicating…"
        />
      }
    >
      <div className="space-y-4">
        <div>
          <label className="field" htmlFor="dup-name">
            Name
          </label>
          <input
            id="dup-name"
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={spec ? `${spec.name} (copy)` : ""}
          />
        </div>
        <div>
          <label className="field" htmlFor="dup-dataset">
            Dataset
          </label>
          <DataSourceSelect
            id="dup-dataset"
            wsId={wsId}
            open={open}
            value={dataSourceId}
            onChange={setDataSourceId}
            allowSame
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
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const save = useMutation({
    mutationFn: () =>
      pipelineSpecsApi.saveAsTemplate(spec!.id, { name: name.trim() || null }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["pipeline-templates", wsId] });
      setName("");
      onClose();
    },
  });
  return (
    <Dialog
      open={spec !== null}
      onClose={onClose}
      title="Save as template"
      description="Saves the steps and model selection, without any dataset, so you can start new pipelines from it."
      footer={
        <DialogFooter
          onClose={onClose}
          onSubmit={() => save.mutate()}
          pending={save.isPending}
          label="Save template"
          pendingLabel="Saving…"
        />
      }
    >
      <div className="space-y-4">
        <div>
          <label className="field" htmlFor="tpl-name">
            Template name
          </label>
          <input
            id="tpl-name"
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={spec?.name ?? ""}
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
  const qc = useQueryClient();
  const del = useMutation({
    mutationFn: () => pipelineSpecsApi.remove(spec!.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["pipeline-specs", projectId] });
      onClose();
    },
  });
  return (
    <Dialog
      open={spec !== null}
      onClose={onClose}
      title="Delete pipeline"
      description={
        spec
          ? `"${spec.name}" and all of its versions will be removed from the list. Existing runs keep their own snapshots.`
          : undefined
      }
      footer={
        <DialogFooter
          onClose={onClose}
          onSubmit={() => del.mutate()}
          pending={del.isPending}
          label="Delete"
          pendingLabel="Deleting…"
          danger
        />
      }
    >
      {del.error ? <p className="error">{errorMessage(del.error)}</p> : null}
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
  const [name, setName] = useState("");
  const [dataSourceId, setDataSourceId] = useState("");
  const [target, setTarget] = useState("");
  const needsTarget =
    template?.task === "classification" || template?.task === "regression";
  const create = useMutation({
    mutationFn: async () => {
      const dataset_id = dataSourceId
        ? await resolveDatasetId(dataSourceId)
        : null;
      return pipelineTemplatesApi.createPipeline(template!.id, {
        project_id: projectId,
        name: name.trim(),
        dataset_id,
        target_column: needsTarget && target.trim() ? target.trim() : null,
      });
    },
    onSuccess: (spec) => {
      setName("");
      setDataSourceId("");
      setTarget("");
      onCreated(spec.id);
    },
  });
  return (
    <Dialog
      open={template !== null}
      onClose={onClose}
      title={template ? `Use "${template.name}"` : "Use template"}
      description="Creates a new pipeline from this template. With a dataset, the template's column references are validated against it."
      footer={
        <DialogFooter
          onClose={onClose}
          onSubmit={() => create.mutate()}
          disabled={name.trim() === ""}
          pending={create.isPending}
          label="Create pipeline"
          pendingLabel="Creating…"
        />
      }
    >
      <div className="space-y-4">
        <div>
          <label className="field" htmlFor="use-tpl-name">
            Name
          </label>
          <input
            id="use-tpl-name"
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div>
          <label className="field" htmlFor="use-tpl-dataset">
            Dataset
          </label>
          <DataSourceSelect
            id="use-tpl-dataset"
            wsId={wsId}
            open={template !== null}
            value={dataSourceId}
            onChange={setDataSourceId}
            allowSame={false}
          />
        </div>
        {needsTarget && dataSourceId && (
          <div>
            <label className="field" htmlFor="use-tpl-target">
              Target column
            </label>
            <input
              id="use-tpl-target"
              className="input"
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              placeholder="e.g. churn"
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
  const qc = useQueryClient();
  const templates = useQuery({
    queryKey: ["pipeline-templates", wsId],
    queryFn: () => pipelineTemplatesApi.list(wsId),
    enabled: !!wsId,
  });
  const [using, setUsing] = useState<PipelineTemplate | null>(null);
  const remove = useMutation({
    mutationFn: (id: string) => pipelineTemplatesApi.remove(id),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["pipeline-templates", wsId] }),
  });

  if (!templates.data || templates.data.length === 0) return null;
  return (
    <section aria-label="Pipeline templates" className="space-y-3">
      <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">
        Templates
      </h2>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {templates.data.map((t) => (
          <Card key={t.id}>
            <div className="flex items-start gap-2.5">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent-50 text-accent-600 dark:bg-ink-800">
                <LayoutTemplate className="h-4 w-4" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium text-ink-900 dark:text-ink-50">
                  {t.name}
                </p>
                <p className="mt-0.5 text-xs text-ink-500">
                  {t.task} · {t.steps.length} step
                  {t.steps.length === 1 ? "" : "s"}
                </p>
              </div>
              <button
                type="button"
                aria-label={`Delete template ${t.name}`}
                className="rounded-md p-1 text-ink-400 hover:bg-ink-100 hover:text-red-600 dark:hover:bg-ink-800"
                onClick={() => remove.mutate(t.id)}
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
            <Button
              variant="primary"
              className="mt-3 w-full"
              onClick={() => setUsing(t)}
            >
              Use template
            </Button>
          </Card>
        ))}
      </div>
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
    </section>
  );
}
