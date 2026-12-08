/**
 * The calls "Start with a question" makes, all to existing routes: a template
 * project on its example data, the same pipeline on the person's own table,
 * a recommender. Kept apart from the page so each sequence is tested alone.
 */
import {
  datasetsApi,
  pipelineSpecsApi,
  projectsApi,
  recommendersApi,
  useCaseTemplatesApi,
  type UseCaseTemplate,
} from '@/api/endpoints';
import { parseApiError } from '@/api/errors';
import type { Dataset, PipelineSpecStep, Run } from '@/api/types';
import type { Recommender } from '@/components/recsys/recsysTypes';
import { applyFix } from '@/components/preflight/preflightFixes';
import type { DoctorFix } from '@/api/doctor';
import type { ColumnMap, OwnPipeline } from './questions';

/** Try `base`, then "base (2)" ... while the server says the name is taken. */
export async function withFreeName<T>(
  base: string,
  takenCode: string,
  create: (name: string) => Promise<T>,
  tries = 5,
): Promise<T> {
  for (let i = 1; ; i++) {
    const name = i === 1 ? base : `${base} (${i})`;
    try {
      return await create(name);
    } catch (e) {
      if (parseApiError(e).code !== takenCode || i >= tries) throw e;
    }
  }
}

/** The newest usable snapshot of a table, taking one first when it has none. */
export async function latestDataset(dataSourceId: string): Promise<Dataset | null> {
  let rows = await datasetsApi.list(dataSourceId);
  if (rows.length === 0) {
    await datasetsApi.refresh(dataSourceId);
    rows = await datasetsApi.list(dataSourceId);
  }
  const usable = rows.filter((d) => d.status !== 'held');
  const pool = usable.length > 0 ? usable : rows;
  if (pool.length === 0) return null;
  return pool.reduce((a, b) => (b.version > a.version ? b : a));
}

/** Column names of a snapshot, in file order. */
export function datasetColumns(dataset: Dataset | null | undefined): string[] {
  return (dataset?.schema_json?.columns ?? []).map((c) => c.name);
}

/** The pipeline after the data doctor's fixes the person accepted (navigation fixes ignored). */
export function withFixes(pipeline: OwnPipeline, fixes: DoctorFix[]): OwnPipeline {
  let steps: PipelineSpecStep[] = pipeline.steps;
  let selection = pipeline.selection;
  let n = 0;
  for (const fix of fixes) {
    const res = applyFix(fix, { steps, selection, newStepId: () => `start-fix-${++n}` });
    if (!res) continue;
    if (res.steps) steps = res.steps;
    if (res.selection) selection = res.selection;
  }
  return { ...pipeline, steps, selection };
}

export interface Started {
  projectId: string;
  specId: string;
  run: Run;
}

/** The template's own project on its example data, then training starts. */
export async function startTemplateExample(
  wsId: string,
  template: UseCaseTemplate,
  names: { project: string; description: string; clientId?: string },
): Promise<Started> {
  const res = await useCaseTemplatesApi.use(wsId, template.id, {
    project_name: names.project,
    pipeline_name: template.title,
    description: names.description,
    ...(names.clientId ? { client_id: names.clientId } : {}),
  });
  const run = await pipelineSpecsApi.execute(res.pipeline_spec_id, {});
  return { projectId: res.project_id, specId: res.pipeline_spec_id, run };
}

/** A project + the question's pipeline on the person's own table, then training starts. */
export async function startOwnModel(
  wsId: string,
  args: {
    project: string;
    description: string;
    pipelineName: string;
    clientId?: string;
    datasetId: string;
    pipeline: OwnPipeline;
  },
): Promise<Started> {
  const project = await withFreeName(args.project, 'project_name_already_exists', (name) =>
    projectsApi.create(wsId, {
      name,
      description: args.description,
      ...(args.clientId ? { client_id: args.clientId } : {}),
    }),
  );
  const spec = await pipelineSpecsApi.create(project.id, {
    name: args.pipelineName,
    task: args.pipeline.task,
    target_column: args.pipeline.target,
    dataset_id: args.datasetId,
    steps: args.pipeline.steps,
    model_selection: args.pipeline.selection,
  });
  const run = await pipelineSpecsApi.execute(spec.id, {});
  return { projectId: project.id, specId: spec.id, run };
}

/** A recommender on an orders table with the default method and list length. */
export function buildRecommender(
  wsId: string,
  name: string,
  dataSourceId: string,
  map: ColumnMap,
): Promise<Recommender> {
  return withFreeName(name, 'recsys_name_taken', (n) =>
    recommendersApi.create(wsId, {
      name: n,
      data_source_id: dataSourceId,
      user_column: map.customer ?? '',
      item_column: map.product ?? '',
      value_column: map.quantity ?? null,
      time_column: map.date ?? null,
      method: 'auto',
      k: 10,
    }),
  );
}
