/**
 * Records the flow-bar page being looked at (mounted once, in the shell). Only
 * after its project and the thing it shows have loaded, so a URL the person
 * cannot open is never remembered; one that turns out to be gone is forgotten.
 */
import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { currentFlowStep } from '@/components/flowSteps';
import { forgetEverywhere, recordVisit, updateFlowMemory } from '@/nav/flowMemory';
import type { NavContextValue } from '@/nav/useNavContext';
import { useAuthStore } from '@/state/auth';

const RUN_ROUTES = ['project.run', 'project.runModelCard', 'project.trial'];

export function useTrackFlow(nav: NavContextValue): void {
  const userId = useAuthStore((s) => s.user?.id ?? null);
  const { pathname, search } = useLocation();
  const { entities, params } = nav;
  const routeId = nav.route?.id ?? '';
  const projectId = nav.level === 'project' ? nav.projectId : undefined;
  const onRun = RUN_ROUTES.includes(routeId);
  const runStatus = onRun ? entities.run?.status : undefined;
  const step = currentFlowStep({
    routeId,
    tab: new URLSearchParams(search).get('tab'),
    runStatus,
  });
  const runId = onRun ? params.runId : undefined;
  const ready =
    !!projectId &&
    entities.project?.id === projectId &&
    (!onRun || (entities.run?.id === runId && (!params.trialId || !!entities.trial))) &&
    (!params.specId || !!entities.pipeline) &&
    (!params.dataSourceId || !!entities.dataset) &&
    (!params.deploymentId || !!entities.deployment);
  const family = entities.pipeline?.family_id;
  const experimentId = entities.pipeline?.experiment_id;
  const { dataSourceId, deploymentId } = params;

  useEffect(() => {
    if (!ready || !projectId) return;
    updateFlowMemory(userId, projectId, (mem) =>
      recordVisit(mem, {
        routeId,
        step,
        pathname,
        search,
        runId,
        datasetId: dataSourceId,
        deploymentId,
        family,
        experimentId,
        at: Date.now(),
      }),
    );
  }, [
    ready,
    userId,
    projectId,
    routeId,
    step,
    pathname,
    search,
    runId,
    dataSourceId,
    deploymentId,
    family,
    experimentId,
  ]);

  const { missing } = nav;
  useEffect(() => {
    if (missing) forgetEverywhere(userId, pathname);
  }, [missing, userId, pathname]);
}
