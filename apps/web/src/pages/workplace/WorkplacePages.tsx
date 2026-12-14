/**
 * Daily-work places that used to be Settings sections or Models tabs, now
 * workspace pages in their sidebar group (nav-personas, U§5 / U§10):
 *
 * - Analyze: Metrics.               - Build: Templates, Custom metrics & estimators.
 * - AI: LLM gateway, Prompts, Traces, Knowledge, Fine-tuning.
 * - Ship: Costs.                    - Automate: Schedules.
 *
 * Each wraps the existing panel in a page header (h1 for focus and the
 * document outline); panels that bring their own visible title get a
 * screen-reader-only h1 instead, so the title is not shown twice.
 */
import { lazy, Suspense, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router-dom';
import { PageHeader } from '@/components/ui/PageHeader';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import type { NavSection } from '@/nav/routes';

const Knowledge = lazy(() => import('@/pages/Knowledge').then((m) => ({ default: m.Knowledge })));
const MetricDefinitions = lazy(() => import('@/pages/MetricDefinitions').then((m) => ({ default: m.MetricDefinitions })));
const SemanticModels = lazy(() => import('@/pages/SemanticModels').then((m) => ({ default: m.SemanticModels })));
const ScheduledReports = lazy(() => import('@/pages/ScheduledReports').then((m) => ({ default: m.ScheduledReports })));
const Costs = lazy(() => import('@/pages/Costs').then((m) => ({ default: m.Costs })));
const Schedules = lazy(() => import('@/pages/Schedules').then((m) => ({ default: m.Schedules })));
const ExperimentTemplates = lazy(() => import('@/pages/ExperimentTemplates').then((m) => ({ default: m.ExperimentTemplates })));
const ModelBreadthPanel = lazy(() => import('@/components/ModelBreadthPanel').then((m) => ({ default: m.ModelBreadthPanel })));
const LlmPanel = lazy(() => import('@/components/llm/LlmPanel').then((m) => ({ default: m.LlmPanel })));
const PromptsPanel = lazy(() => import('@/components/genai/PromptsPanel').then((m) => ({ default: m.PromptsPanel })));
const TracesPanel = lazy(() => import('@/components/genai/TracesPanel').then((m) => ({ default: m.TracesPanel })));
const AgentsPanel = lazy(() => import('@/components/agentrt/AgentsPanel').then((m) => ({ default: m.AgentsPanel })));
const FinetunePanel = lazy(() => import('@/components/finetune/FinetunePanel').then((m) => ({ default: m.FinetunePanel })));

function WorkplacePage({
  section,
  ownTitle = false,
  children,
}: {
  section: NavSection;
  /** The panel shows its own visible title: keep the h1 for screen readers only. */
  ownTitle?: boolean;
  children: ReactNode;
}) {
  const { t } = useTranslation('nav');
  const title = t(`sections.${section}` as 'sections.home');
  return (
    <div className="space-y-5">
      {ownTitle ? <h1 className="sr-only">{title}</h1> : <PageHeader title={title} />}
      <Suspense fallback={<div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>}>
        {children}
      </Suspense>
    </div>
  );
}

const useWs = () => useParams<{ wsId: string }>().wsId ?? '';

export function KnowledgePage() {
  return (
    <WorkplacePage section="knowledge" ownTitle>
      <Knowledge />
    </WorkplacePage>
  );
}

export function MetricsPage() {
  return (
    <WorkplacePage section="metrics" ownTitle>
      <MetricDefinitions />
    </WorkplacePage>
  );
}

export function SemanticModelsPage() {
  return (
    <WorkplacePage section="semantic" ownTitle>
      <SemanticModels />
    </WorkplacePage>
  );
}

/** Scheduled reports and threshold alerts (analyst-reports), out of Settings > Automation. */
export function SubscriptionsPage() {
  return (
    <WorkplacePage section="subscriptions" ownTitle>
      <ScheduledReports />
    </WorkplacePage>
  );
}

export function CostsPage() {
  return (
    <WorkplacePage section="costs" ownTitle>
      <Costs />
    </WorkplacePage>
  );
}

export function SchedulesPage() {
  return (
    <WorkplacePage section="schedules">
      <Schedules />
    </WorkplacePage>
  );
}

export function TemplatesPage() {
  return (
    <WorkplacePage section="templates">
      <ExperimentTemplates />
    </WorkplacePage>
  );
}

export function ModelExtensionsPage() {
  const wsId = useWs();
  return (
    <WorkplacePage section="modelExtensions" ownTitle>
      <ModelBreadthPanel wsId={wsId} />
    </WorkplacePage>
  );
}

export function LlmEndpointsPage() {
  const wsId = useWs();
  return (
    <WorkplacePage section="llmEndpoints">
      <LlmPanel wsId={wsId} />
    </WorkplacePage>
  );
}

/** AI agents (agentcore): agents, versions, runs and the approval inbox; formerly a Models tab. */
export function AgentsPage() {
  const wsId = useWs();
  const { canWrite } = useWorkspaceAccess(wsId);
  return (
    <WorkplacePage section="agents">
      <AgentsPanel wsId={wsId} canWrite={canWrite} />
    </WorkplacePage>
  );
}

export function PromptsPage() {
  const wsId = useWs();
  const { canWrite } = useWorkspaceAccess(wsId);
  return (
    <WorkplacePage section="prompts">
      <PromptsPanel wsId={wsId} canWrite={canWrite} />
    </WorkplacePage>
  );
}

export function TracesPage() {
  const wsId = useWs();
  const { canWrite, isAdmin } = useWorkspaceAccess(wsId);
  return (
    <WorkplacePage section="traces">
      <TracesPanel wsId={wsId} canWrite={canWrite} isAdmin={isAdmin} />
    </WorkplacePage>
  );
}

export function FinetunePage() {
  const wsId = useWs();
  return (
    <WorkplacePage section="finetune" ownTitle>
      <FinetunePanel wsId={wsId} />
    </WorkplacePage>
  );
}
