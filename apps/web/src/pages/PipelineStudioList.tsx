/**
 * /workspaces/:wsId/projects/:projectId/pipeline-studio — list of this
 * project's `PipelineSpec` families (latest version each) + a "New
 * pipeline" creation dialog.
 *
 * Users can have multiple independent pipelines against the same
 * dataset (PORPUSE.md §3) — this list (plus the family version switcher
 * inside the editor itself) is the "list/switch between them" surface
 * the sub-project brief calls for.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  dataSourcesApi,
  datasetsApi,
  experimentsApi,
  pipelineSpecsApi,
  projectsApi,
  workspacesApi,
} from "@/api/endpoints";
import { errorMessage } from "@/api/client";
import { BackButton } from "@/components/BackButton";
import {
  DeleteDialog,
  DuplicateDialog,
  SaveTemplateDialog,
  TemplatesGallery,
} from "@/components/PipelineManagement";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Copy, LayoutTemplate, Trash2 } from "lucide-react";
import { Dialog } from "@/components/Dialog";
import type { PipelineSpecRead, TaskType } from "@/api/types";

interface TaskOption {
  value: TaskType;
  label: string;
  needsTarget: boolean;
}

// time_series is deliberately excluded — the backend rejects
// custom_preprocessing pipelines for it today (see pipeline_steps.py).
const TASK_OPTIONS: TaskOption[] = [
  { value: "classification", label: "Classification", needsTarget: true },
  { value: "regression", label: "Regression", needsTarget: true },
  { value: "clustering", label: "Clustering", needsTarget: false },
  { value: "anomaly", label: "Anomaly detection", needsTarget: false },
];

export function PipelineStudioList() {
  const { wsId = "", projectId = "" } = useParams<{
    wsId: string;
    projectId: string;
  }>();
  const nav = useNavigate();
  const qc = useQueryClient();

  const ws = useQuery({
    queryKey: ["workspaces", wsId],
    queryFn: () => workspacesApi.get(wsId),
    enabled: !!wsId,
  });
  const project = useQuery({
    queryKey: ["projects", wsId, projectId],
    queryFn: () => projectsApi.get(wsId, projectId),
    enabled: !!wsId && !!projectId,
  });
  const specs = useQuery({
    queryKey: ["pipeline-specs", projectId],
    queryFn: () => pipelineSpecsApi.listForProject(projectId),
    enabled: !!projectId,
  });
  // PipelineSpecResponse doesn't carry `task` — it lives on the backing
  // Experiment. Join it in for the list's task pill.
  const experiments = useQuery({
    queryKey: ["experiments", projectId],
    queryFn: () => experimentsApi.list(projectId),
    enabled: !!projectId,
  });
  const taskByExperimentId = useMemo(() => {
    const m = new Map<string, TaskType>();
    for (const e of experiments.data ?? []) m.set(e.id, e.task);
    return m;
  }, [experiments.data]);

  const [createOpen, setCreateOpen] = useState(false);
  const [duplicating, setDuplicating] = useState<PipelineSpecRead | null>(null);
  const [templating, setTemplating] = useState<PipelineSpecRead | null>(null);
  const [deleting, setDeleting] = useState<PipelineSpecRead | null>(null);

  return (
    <div className="space-y-8">
      <header className="space-y-2">
        <BackButton />
        <nav className="text-xs text-ink-500">
          <Link to="/" className="hover:text-ink-900 dark:hover:text-ink-50">
            Workspaces
          </Link>
          <span className="mx-1.5 text-ink-300 dark:text-ink-700">/</span>
          <Link
            to={`/workspaces/${wsId}`}
            className="hover:text-ink-900 dark:hover:text-ink-50"
          >
            {ws.data?.name ?? "…"}
          </Link>
          <span className="mx-1.5 text-ink-300 dark:text-ink-700">/</span>
          <Link
            to={`/workspaces/${wsId}/projects/${projectId}`}
            className="hover:text-ink-900 dark:hover:text-ink-50"
          >
            {project.data?.name ?? "…"}
          </Link>
          <span className="mx-1.5 text-ink-300 dark:text-ink-700">/</span>
          <span className="text-ink-700 dark:text-ink-300">
            Pipeline Studio
          </span>
        </nav>
        <div className="flex items-end justify-between gap-4">
          <div>
            <h1 className="h-page">Pipeline Studio</h1>
            <p className="mt-2 text-sm text-ink-500 max-w-2xl">
              Build a visual, block-based preprocessing + model recipe. Every
              save creates a new version — nothing is ever overwritten.
            </p>
          </div>
          <button
            type="button"
            className="btn-primary shrink-0"
            onClick={() => setCreateOpen(true)}
          >
            <PlusIcon />
            New pipeline
          </button>
        </div>
      </header>

      {specs.isLoading && (
        <div className="card text-sm text-ink-500">Loading…</div>
      )}
      {specs.error && (
        <div className="card text-sm text-danger-600">
          {errorMessage(specs.error)}
        </div>
      )}

      {specs.data && specs.data.length === 0 && (
        <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-10 text-center">
          <div className="mx-auto h-10 w-10 rounded-lg bg-ink-100 dark:bg-ink-800 text-ink-500 flex items-center justify-center mb-3">
            <FlowIcon />
          </div>
          <h3 className="text-base font-semibold text-ink-900 dark:text-ink-50">
            No pipelines yet
          </h3>
          <p className="mt-1.5 text-sm text-ink-500 max-w-sm mx-auto">
            Assemble a chain of preprocessing steps and a model selection, then
            run it against a dataset.
          </p>
          <button
            type="button"
            className="btn-primary mt-5 inline-flex"
            onClick={() => setCreateOpen(true)}
          >
            <PlusIcon />
            Create your first pipeline
          </button>
        </div>
      )}

      {specs.data && specs.data.length > 0 && (
        <Card className="overflow-hidden">
          <ul className="-mx-3.5 -my-3 divide-y divide-[#f1f1f3] dark:divide-ink-800">
            {specs.data.map((spec) => (
              <li
                key={spec.id}
                className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-3 hover:bg-ink-50 dark:hover:bg-ink-950/40"
              >
                <Link
                  to={`/workspaces/${wsId}/projects/${projectId}/pipeline-studio/${spec.id}`}
                  className="flex min-w-0 flex-1 items-center gap-3"
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-ink-100 text-ink-500 dark:bg-ink-800">
                    <FlowIcon />
                  </span>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-ink-900 dark:text-ink-50">
                      {spec.name}
                    </p>
                    <p className="mt-0.5 truncate text-xs text-ink-500">
                      {taskByExperimentId.get(spec.experiment_id) && (
                        <span className="pill-neutral mr-1.5">
                          {taskByExperimentId.get(spec.experiment_id)}
                        </span>
                      )}
                      {spec.steps.length} step
                      {spec.steps.length === 1 ? "" : "s"}
                    </p>
                  </div>
                </Link>
                <div className="flex shrink-0 items-center gap-1">
                  <span className="pill-accent mr-2 text-[10px] uppercase tracking-wide">
                    v{spec.version}
                  </span>
                  <span className="mr-2 hidden text-xs tabular-nums text-ink-400 sm:inline">
                    {new Date(spec.created_at).toLocaleDateString()}
                  </span>
                  <Button
                    variant="ghost"
                    icon={Copy}
                    aria-label={`Duplicate ${spec.name}`}
                    title="Duplicate"
                    onClick={() => setDuplicating(spec)}
                  />
                  <Button
                    variant="ghost"
                    icon={LayoutTemplate}
                    aria-label={`Save ${spec.name} as template`}
                    title="Save as template"
                    onClick={() => setTemplating(spec)}
                  />
                  <Button
                    variant="ghost"
                    icon={Trash2}
                    aria-label={`Delete ${spec.name}`}
                    title="Delete"
                    onClick={() => setDeleting(spec)}
                  />
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <TemplatesGallery
        wsId={wsId}
        projectId={projectId}
        onCreated={(id) => {
          qc.invalidateQueries({ queryKey: ["pipeline-specs", projectId] });
          nav(
            `/workspaces/${wsId}/projects/${projectId}/pipeline-studio/${id}`,
          );
        }}
      />
      <DuplicateDialog
        spec={duplicating}
        wsId={wsId}
        projectId={projectId}
        onClose={() => setDuplicating(null)}
      />
      <SaveTemplateDialog
        spec={templating}
        wsId={wsId}
        onClose={() => setTemplating(null)}
      />
      <DeleteDialog
        spec={deleting}
        projectId={projectId}
        onClose={() => setDeleting(null)}
      />

      <CreatePipelineDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        wsId={wsId}
        projectId={projectId}
        onCreated={(specId) => {
          qc.invalidateQueries({ queryKey: ["pipeline-specs", projectId] });
          nav(
            `/workspaces/${wsId}/projects/${projectId}/pipeline-studio/${specId}`,
          );
        }}
      />
    </div>
  );
}

// ─── Create dialog ────────────────────────────────────────────────

function CreatePipelineDialog({
  open,
  onClose,
  wsId,
  projectId,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  wsId: string;
  projectId: string;
  onCreated: (specId: string) => void;
}) {
  const [name, setName] = useState("");
  const [task, setTask] = useState<TaskType>("classification");
  const [dataSourceId, setDataSourceId] = useState("");
  const [target, setTarget] = useState("");

  const dataSources = useQuery({
    queryKey: ["data-sources", wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: open && !!wsId,
  });
  const csvs = (dataSources.data ?? []).filter((d) => d.kind === "csv_upload");

  const taskCfg = TASK_OPTIONS.find((t) => t.value === task) ?? TASK_OPTIONS[0];

  const profile = useQuery({
    queryKey: ["data-sources", dataSourceId, "profile-for-create"],
    queryFn: () => dataSourcesApi.profile(dataSourceId, 1),
    enabled: open && !!dataSourceId && taskCfg.needsTarget,
  });

  const create = useMutation({
    mutationFn: async () => {
      // Ensure a Dataset snapshot exists — PipelineSpec.dataset_id is a FK
      // to `datasets`, not `data_sources`. The API resolves it back to this
      // DataSource on every read, so nothing needs remembering client-side.
      let datasets = await datasetsApi.list(dataSourceId);
      if (datasets.length === 0) {
        await datasetsApi.refresh(dataSourceId);
        datasets = await datasetsApi.list(dataSourceId);
      }
      const dataset = datasets[datasets.length - 1];
      if (!dataset) throw new Error("Could not snapshot this data source.");

      return pipelineSpecsApi.create(projectId, {
        name: name.trim(),
        task,
        target_column: taskCfg.needsTarget ? target.trim() || null : null,
        dataset_id: dataset.id,
        steps: [],
        model_selection: { mode: "single" },
      });
    },
    onSuccess: (spec) => {
      setName("");
      setDataSourceId("");
      setTarget("");
      onCreated(spec.id);
    },
  });

  const canSubmit =
    name.trim().length > 0 &&
    dataSourceId !== "" &&
    (!taskCfg.needsTarget || target.trim().length > 0) &&
    !create.isPending;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="New pipeline"
      description="Pick a task and dataset to start building. You can edit everything after creating it."
      footer={
        <div className="flex items-center justify-end gap-2 w-full">
          <button
            type="button"
            className="btn-secondary"
            onClick={onClose}
            data-dialog-close
          >
            Cancel
          </button>
          <button
            type="button"
            className="btn-primary"
            disabled={!canSubmit}
            onClick={() => create.mutate()}
          >
            {create.isPending ? "Creating…" : "Create pipeline"}
          </button>
        </div>
      }
    >
      <div className="space-y-4">
        <div>
          <label className="field" htmlFor="pipeline-name">
            Name
          </label>
          <input
            id="pipeline-name"
            className="input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. customer churn recipe"
          />
        </div>

        <div>
          <label className="field" htmlFor="pipeline-task">
            Task
          </label>
          <select
            id="pipeline-task"
            className="input"
            value={task}
            onChange={(e) => {
              setTask(e.target.value as TaskType);
              setTarget("");
            }}
          >
            {TASK_OPTIONS.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="field" htmlFor="pipeline-dataset">
            Dataset
          </label>
          {csvs.length === 0 ? (
            <p className="text-xs text-ink-500">
              No CSV data sources in this workspace yet — upload one first.
            </p>
          ) : (
            <select
              id="pipeline-dataset"
              className="input"
              value={dataSourceId}
              onChange={(e) => setDataSourceId(e.target.value)}
            >
              <option value="">— pick a data source —</option>
              {csvs.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          )}
        </div>

        {taskCfg.needsTarget && dataSourceId && (
          <div>
            <label className="field" htmlFor="pipeline-target">
              Target column
            </label>
            {profile.data?.columns && profile.data.columns.length > 0 ? (
              <select
                id="pipeline-target"
                className="input"
                value={target}
                onChange={(e) => setTarget(e.target.value)}
              >
                <option value="">— pick a column —</option>
                {profile.data.columns.map((c) => (
                  <option key={c.name} value={c.name}>
                    {c.name}
                  </option>
                ))}
              </select>
            ) : (
              <input
                id="pipeline-target"
                className="input"
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                placeholder="e.g. churn"
              />
            )}
          </div>
        )}

        {create.error && <p className="error">{errorMessage(create.error)}</p>}
      </div>
    </Dialog>
  );
}

// ─── icons ────────────────────────────────────────────────────────

const sx = {
  width: "14",
  height: "14",
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: "1.75",
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
};
function PlusIcon() {
  return (
    <svg {...sx}>
      <path d="M12 5v14" />
      <path d="M5 12h14" />
    </svg>
  );
}
function FlowIcon() {
  return (
    <svg {...sx}>
      <rect x="4" y="3" width="6" height="6" rx="1" />
      <rect x="14" y="15" width="6" height="6" rx="1" />
      <path d="M7 9v3a3 3 0 0 0 3 3h4" />
    </svg>
  );
}
