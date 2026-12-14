/**
 * "Continue where you left off": mount once in the shell. Records every
 * entity page the person opens (dataset, model, endpoint, run, project,
 * experiment, recipe) once its name has loaded, so a URL they cannot open
 * is never remembered.
 */
import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { useNavContext } from '@/nav/useNavContext';
import { useRecordRecent } from '@/state/uiState';
import type { NavEntities } from '@/nav/routes';

/** Route id -> recent kind, and how to read the entity's name. */
export const RECENT_ROUTES: Record<string, { kind: string; name: (e: NavEntities) => string | undefined }> = {
  'workspace.dataset': { kind: 'dataset', name: (e) => e.dataset?.name },
  'workspace.model': { kind: 'model', name: (e) => e.model?.name },
  'workspace.deployment': { kind: 'endpoint', name: (e) => e.deployment?.endpoint_slug },
  'project.overview': { kind: 'project', name: (e) => e.project?.name },
  'project.experiment': { kind: 'experiment', name: (e) => e.experiment?.name.replace(/^pipeline-studio:/, '') },
  'project.pipeline': { kind: 'recipe', name: (e) => e.pipeline?.name },
  'project.run': {
    kind: 'run',
    name: (e) => (e.run ? `${e.run.id.slice(0, 6)}${e.project?.name ? ` · ${e.project.name}` : ''}` : undefined),
  },
};

export function useTrackRecents(): void {
  const nav = useNavContext();
  const { pathname } = useLocation();
  const record = useRecordRecent();
  const spec = nav.route ? RECENT_ROUTES[nav.route.id] : undefined;
  const label = spec?.name(nav.entities);
  useEffect(() => {
    if (!spec || !label) return;
    record({ path: pathname, label: label.slice(0, 160), kind: spec.kind, ws_id: nav.wsId, at: new Date().toISOString() });
  }, [spec, label, pathname, nav.wsId, record]);
}
