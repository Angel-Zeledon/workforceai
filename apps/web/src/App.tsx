import { lazy, Suspense } from 'react';
import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom';
import { AuthGate, GuestOnly } from '@/components/AuthGate';
import { BootstrapGate } from '@/components/BootstrapGate';
import { AppErrorBoundary } from '@/components/AppErrorBoundary';
import { SessionSync } from '@/components/SessionSync';
import { DocumentTitle, ScrollToTop } from '@/components/RouteEffects';
import { NotFound } from '@/pages/NotFound';
import { LEGACY_SETTINGS_REDIRECTS, isSettingsSection, movedSettingsTarget, settingsPath } from '@/nav/settingsSections';
import { goPath } from '@/nav/go';
import { useAuthStore } from '@/state/auth';
import { Layout } from '@/components/Layout';
import { Setup } from '@/pages/Setup';
import { Login } from '@/pages/Login';
import { Signup } from '@/pages/Signup';
import { ForgotPassword } from '@/pages/ForgotPassword';
import { ResetPassword } from '@/pages/ResetPassword';
import { VerifyEmail } from '@/pages/VerifyEmail';
import { GoogleCallback } from '@/pages/GoogleCallback';
import { VerifiedGate } from '@/components/VerifiedGate';
import { CookieNotice } from '@/components/CookieNotice';
import { PwaPrompts } from '@/pwa/PwaPrompts';
import { FullPageLoader } from '@/components/FullPageState';
import type * as WorkplaceModule from '@/pages/workplace/WorkplacePages';

// Route-level code splitting: auth pages, the shell and 404 stay eager so
// the first paint of /login and /setup needs no extra round trip.
const StatusPage = lazy(() => import('@/pages/StatusPage').then((m) => ({ default: m.StatusPage })));
const Terms = lazy(() => import('@/legal/Terms').then((m) => ({ default: m.Terms })));
const Privacy = lazy(() => import('@/legal/Privacy').then((m) => ({ default: m.Privacy })));
const Cookies = lazy(() => import('@/legal/Cookies').then((m) => ({ default: m.Cookies })));
const Workspaces = lazy(() => import('@/pages/Workspaces').then((m) => ({ default: m.Workspaces })));
const WorkspaceTransfer = lazy(() => import('@/pages/WorkspaceTransfer').then((m) => ({ default: m.WorkspaceTransfer })));
const WorkspaceDetail = lazy(() => import('@/pages/WorkspaceDetail').then((m) => ({ default: m.WorkspaceDetail })));
// nav-personas: role home, placeholders of in-flight areas, pages moved out of Settings and Models.
const WorkspaceHome = lazy(() => import('@/pages/home/WorkspaceHome').then((m) => ({ default: m.WorkspaceHome })));
const workplace = (name: keyof typeof WorkplaceModule) =>
  lazy(() => import('@/pages/workplace/WorkplacePages').then((m) => ({ default: m[name] })));
const KnowledgePage = workplace('KnowledgePage');
const MetricsPage = workplace('MetricsPage');
const SemanticModelsPage = workplace('SemanticModelsPage');
const SubscriptionsPage = workplace('SubscriptionsPage');
const CostsPage = workplace('CostsPage');
const SchedulesPage = workplace('SchedulesPage');
const TemplatesPage = workplace('TemplatesPage');
const ModelExtensionsPage = workplace('ModelExtensionsPage');
const LlmEndpointsPage = workplace('LlmEndpointsPage');
const PromptsPage = workplace('PromptsPage');
const TracesPage = workplace('TracesPage');
const FinetunePage = workplace('FinetunePage');
const ProjectDetail = lazy(() => import('@/pages/ProjectDetail').then((m) => ({ default: m.ProjectDetail })));
const NewExperiment = lazy(() => import('@/pages/NewExperiment').then((m) => ({ default: m.NewExperiment })));
const ExperimentDetail = lazy(() => import('@/pages/ExperimentDetail').then((m) => ({ default: m.ExperimentDetail })));
const TrackingRuns = lazy(() => import('@/pages/TrackingRuns').then((m) => ({ default: m.TrackingRuns })));
const TrackingCompare = lazy(() => import('@/pages/TrackingCompare').then((m) => ({ default: m.TrackingCompare })));
// Run charts: the trackcompat run-metric boards (BI dashboards own /dashboards).
const RunCharts = lazy(() => import('@/pages/RunBoards').then((m) => ({ default: m.RunBoards })));
const RunChartView = lazy(() => import('@/pages/RunBoardView').then((m) => ({ default: m.RunBoardView })));
const Dashboards = lazy(() => import('@/pages/Dashboards').then((m) => ({ default: m.Dashboards })));
const DashboardPage = lazy(() => import('@/pages/DashboardPage').then((m) => ({ default: m.DashboardPage })));
const Reports = lazy(() => import('@/pages/Reports').then((m) => ({ default: m.Reports })));
const ReportEditor = lazy(() => import('@/pages/ReportEditor').then((m) => ({ default: m.ReportEditor })));
const WorkspaceRuns = lazy(() => import('@/pages/WorkspaceRuns').then((m) => ({ default: m.WorkspaceRuns })));
const Orchestration = lazy(() => import('@/pages/Orchestration').then((m) => ({ default: m.Orchestration })));
const OrchestrationDetail = lazy(() => import('@/pages/OrchestrationDetail').then((m) => ({ default: m.OrchestrationDetail })));
const WorkspacePipelines = lazy(() => import('@/pages/WorkspacePipelines').then((m) => ({ default: m.WorkspacePipelines })));
const Optimization = lazy(() => import('@/pages/Optimization').then((m) => ({ default: m.Optimization })));
const OptimizationStudy = lazy(() => import('@/pages/OptimizationStudy').then((m) => ({ default: m.OptimizationStudy })));
const ProjectRuns = lazy(() => import('@/pages/ProjectRuns').then((m) => ({ default: m.ProjectRuns })));
const RunDetail = lazy(() => import('@/pages/RunDetail').then((m) => ({ default: m.RunDetail })));
const TrialRoute = lazy(() => import('@/pages/TrialDetail').then((m) => ({ default: m.TrialRoute })));
const EvidenceVerify = lazy(() => import('@/pages/EvidenceVerify').then((m) => ({ default: m.EvidenceVerify })));
const ModelCard = lazy(() => import('@/pages/ModelCard').then((m) => ({ default: m.ModelCard })));
const DataProfile = lazy(() => import('@/pages/DataProfile').then((m) => ({ default: m.DataProfile })));
const WorkspaceSettings = lazy(() => import('@/pages/WorkspaceSettings').then((m) => ({ default: m.WorkspaceSettings })));
const Deployments = lazy(() => import('@/pages/Deployments').then((m) => ({ default: m.Deployments })));
const DeploymentDetail = lazy(() => import('@/pages/DeploymentDetail').then((m) => ({ default: m.DeploymentDetail })));
const AccountSettings = lazy(() => import('@/pages/AccountSettings').then((m) => ({ default: m.AccountSettings })));
const WorkspaceAuditLogs = lazy(() => import('@/pages/WorkspaceAuditLogs').then((m) => ({ default: m.WorkspaceAuditLogs })));
const AdminUsers = lazy(() => import('@/pages/AdminUsers').then((m) => ({ default: m.AdminUsers })));
const UseCaseTemplates = lazy(() => import('@/pages/UseCaseTemplates').then((m) => ({ default: m.UseCaseTemplates })));
const StartFlow = lazy(() => import('@/pages/StartFlow').then((m) => ({ default: m.StartFlow })));
const Catalog = lazy(() => import('@/pages/Catalog').then((m) => ({ default: m.Catalog })));
const Transforms = lazy(() => import('@/pages/Transforms').then((m) => ({ default: m.Transforms })));
const RagOps = lazy(() => import('@/pages/RagOps').then((m) => ({ default: m.RagOps })));
const Agents = lazy(() => import('@/pages/Agents').then((m) => ({ default: m.Agents })));
const PublicAgentChat = lazy(() => import('@/pages/PublicAgentChat').then((m) => ({ default: m.PublicAgentChat })));
const NotebookServers = lazy(() => import('@/pages/NotebookServers').then((m) => ({ default: m.NotebookServers })));
const DeviceApprove = lazy(() => import('@/pages/DeviceApprove').then((m) => ({ default: m.DeviceApprove })));
const Notebooks = lazy(() => import('@/pages/Notebooks').then((m) => ({ default: m.Notebooks })));
const NotebookCollab = lazy(() => import('@/pages/NotebookCollab').then((m) => ({ default: m.NotebookCollab })));
const NotebookEditor = lazy(() => import('@/pages/NotebookEditor').then((m) => ({ default: m.NotebookEditor })));
const Analyses = lazy(() => import('@/pages/Analyses').then((m) => ({ default: m.Analyses })));
const RegisteredModels = lazy(() => import('@/pages/RegisteredModels').then((m) => ({ default: m.RegisteredModels })));
const RegisteredModelDetail = lazy(() => import('@/pages/RegisteredModelDetail').then((m) => ({ default: m.RegisteredModelDetail })));
const Science = lazy(() => import('@/pages/Science').then((m) => ({ default: m.Science })));
const Explore = lazy(() => import('@/pages/Explore').then((m) => ({ default: m.Explore })));
const Requests = lazy(() => import('@/pages/Requests').then((m) => ({ default: m.Requests })));
const Datasets = lazy(() => import('@/pages/Datasets').then((m) => ({ default: m.Datasets })));
const ImageSource = lazy(() => import('@/pages/ImageSource').then((m) => ({ default: m.ImageSource })));
const PrepareData = lazy(() => import('@/pages/PrepareData').then((m) => ({ default: m.PrepareData })));
const AllDatasets = lazy(() => import('@/pages/AllDatasets').then((m) => ({ default: m.AllDatasets })));
const Labeling = lazy(() => import('@/pages/Labeling').then((m) => ({ default: m.Labeling })));
const LabelingProject = lazy(() =>
  import('@/pages/LabelingProject').then((m) => ({ default: m.LabelingProject })),
);
const Customers = lazy(() => import('@/pages/Customers').then((m) => ({ default: m.Customers })));
const Queries = lazy(() => import('@/pages/Queries').then((m) => ({ default: m.Queries })));
const FeatureStore = lazy(() => import('@/pages/FeatureStore').then((m) => ({ default: m.FeatureStore })));
const Inbox = lazy(() => import('@/pages/Inbox').then((m) => ({ default: m.Inbox })));
const PipelineStudioList = lazy(() => import('@/pages/PipelineStudioList').then((m) => ({ default: m.PipelineStudioList })));
const PipelineStudio = lazy(() => import('@/pages/PipelineStudio').then((m) => ({ default: m.PipelineStudio })));
const TrainingJobs = lazy(() => import('@/pages/TrainingJobs').then((m) => ({ default: m.TrainingJobs })));
const NewTrainingJob = lazy(() => import('@/pages/NewTrainingJob').then((m) => ({ default: m.NewTrainingJob })));
const TrainingJobDetail = lazy(() => import('@/pages/TrainingJobDetail').then((m) => ({ default: m.TrainingJobDetail })));
const ModelPackages = lazy(() => import('@/pages/ModelPackages').then((m) => ({ default: m.ModelPackages })));
const ModelPackageDetail = lazy(() => import('@/pages/ModelPackageDetail').then((m) => ({ default: m.ModelPackageDetail })));

/**
 * Routing, outermost first: the error boundary (no blank page on a crash),
 * `BootstrapGate` (first run -> /setup), then per route `GuestOnly` (signed-in
 * users skip the auth pages) or `AuthGate` (signed-out users go to /login and
 * come back). Every redirect replaces history, so Back never loops.
 */
export default function App() {
  const { pathname } = useLocation();
  return (
    <AppErrorBoundary resetKey={pathname}>
      <SessionSync />
      <DocumentTitle />
      <ScrollToTop />
      <BootstrapGate>
        <AppRoutes />
      </BootstrapGate>
      <CookieNotice />
      <PwaPrompts />
    </AppErrorBoundary>
  );
}

/**
 * Redirect that keeps old bookmarks working: fills `:params` from the current
 * URL, merges `search` over the existing query and keeps the hash. Replaces
 * history so Back never loops.
 */
function Redirect({ to, search, hash }: { to: string; search?: Record<string, string>; hash?: string }) {
  const params = useParams();
  const loc = useLocation();
  const pathname = to.replace(/:(\w+)/g, (_, k: string) => encodeURIComponent(params[k] ?? ''));
  const sp = new URLSearchParams(loc.search);
  for (const [k, v] of Object.entries(search ?? {})) sp.set(k, v);
  const qs = sp.toString();
  return <Navigate replace to={{ pathname, search: qs ? `?${qs}` : '', hash: hash ? `#${hash}` : loc.hash }} />;
}

/** `/go/:section`: sends the reader to that section of their current context. */
function GoRoute() {
  const { section } = useParams();
  const userId = useAuthStore((s) => s.user?.id ?? null);
  return <Navigate replace to={goPath(userId, section)} />;
}

/**
 * Settings hub; a section that moved to a workspace page redirects there,
 * an unknown section slug is a 404 rather than General.
 */
function SettingsRoute() {
  const { settingsTab, wsId = '' } = useParams();
  const { hash } = useLocation();
  const moved = movedSettingsTarget(wsId, settingsTab, hash);
  if (moved) return <Navigate replace to={moved} />;
  if (settingsTab !== undefined && !isSettingsSection(settingsTab)) return <NotFound />;
  return <WorkspaceSettings />;
}

function AppRoutes() {
  return (
    <Suspense fallback={<FullPageLoader />}>
    <Routes>
      <Route path="/setup" element={<GuestOnly><Setup /></GuestOnly>} />
      <Route path="/login" element={<GuestOnly><Login /></GuestOnly>} />
      <Route path="/signup" element={<GuestOnly><Signup /></GuestOnly>} />
      <Route path="/forgot-password" element={<GuestOnly><ForgotPassword /></GuestOnly>} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route path="/auth/google/callback" element={<GoogleCallback />} />
      <Route path="/verify-email" element={<AuthGate><VerifyEmail /></AuthGate>} />
      <Route path="/status" element={<StatusPage />} />
      <Route path="/legal/terms" element={<Terms />} />
      <Route path="/legal/privacy" element={<Privacy />} />
      <Route path="/legal/cookies" element={<Cookies />} />
      <Route path="/a/:token" element={<PublicAgentChat />} />
      <Route
        element={
          <AuthGate>
            <VerifiedGate>
              <Layout />
            </VerifiedGate>
          </AuthGate>
        }
      >
        <Route index element={<Workspaces />} />
        <Route path="/workspaces" element={<Workspaces />} />
        <Route path="/go/:section" element={<GoRoute />} />
        <Route path="/workspace-transfers/:id" element={<WorkspaceTransfer />} />
        {/* Workspace-wide lists: where the sidebar lands when no project can be resolved. */}
        <Route path="/workspaces/:wsId/runs" element={<WorkspaceRuns />} />
        <Route path="/workspaces/:wsId/pipelines" element={<WorkspacePipelines />} />
        <Route path="/workspaces/:wsId/dashboards" element={<Dashboards />} />
        <Route path="/workspaces/:wsId/dashboards/:dashboardId" element={<DashboardPage />} />
        <Route path="/workspaces/:wsId/reports" element={<Reports />} />
        <Route path="/workspaces/:wsId/runs/charts" element={<RunCharts />} />
        <Route path="/workspaces/:wsId/runs/charts/:dashId" element={<RunChartView />} />
        {/* nav-personas: areas arriving with in-flight branches (swap the element when they merge, see nav/areas.ts). */}
        <Route path="/workspaces/:wsId/semantic-models" element={<SemanticModelsPage />} />
        <Route path="/workspaces/:wsId/subscriptions" element={<SubscriptionsPage />} />
        <Route path="/workspaces/:wsId/agents" element={<Agents />} />
        <Route path="/workspaces/:wsId/agents/:agentId" element={<Agents />} />
        {/* nav-personas: daily-work places that left Settings and the Models tabs. */}
        <Route path="/workspaces/:wsId/knowledge" element={<KnowledgePage />} />
        <Route path="/workspaces/:wsId/metrics" element={<MetricsPage />} />
        <Route path="/workspaces/:wsId/costs" element={<CostsPage />} />
        <Route path="/workspaces/:wsId/schedules" element={<SchedulesPage />} />
        <Route path="/workspaces/:wsId/templates" element={<TemplatesPage />} />
        <Route path="/workspaces/:wsId/model-extensions" element={<ModelExtensionsPage />} />
        <Route path="/workspaces/:wsId/llm-endpoints" element={<LlmEndpointsPage />} />
        <Route path="/workspaces/:wsId/prompts" element={<PromptsPage />} />
        <Route path="/workspaces/:wsId/traces" element={<TracesPage />} />
        <Route path="/workspaces/:wsId/finetune" element={<FinetunePage />} />
        {/* pred-to-data named the run boards /runboards: same pages as Run charts. */}
        <Route path="/workspaces/:wsId/runboards" element={<Redirect to="/workspaces/:wsId/runs/charts" />} />
        <Route path="/workspaces/:wsId/runboards/:dashId" element={<Redirect to="/workspaces/:wsId/runs/charts/:dashId" />} />
        <Route path="/workspaces/:wsId/reports/:reportId" element={<ReportEditor />} />
        <Route path="/workspaces/:wsId/orchestration" element={<Orchestration />} />
        <Route path="/workspaces/:wsId/orchestration/:pipelineId" element={<OrchestrationDetail />} />
        {/* Project Runs list (navigation redesign). */}
        <Route
          path="/workspaces/:wsId/projects/:projectId/runs"
          element={<ProjectRuns />}
        />
        <Route
          path="/workspaces/:wsId/projects/:projectId/tracking"
          element={<TrackingRuns />}
        />
        <Route
          path="/workspaces/:wsId/projects/:projectId/optimization"
          element={<Optimization />}
        />
        <Route
          path="/workspaces/:wsId/projects/:projectId/optimization/:studyId"
          element={<OptimizationStudy />}
        />
        <Route
          path="/workspaces/:wsId/projects/:projectId/tracking/compare"
          element={<TrackingCompare />}
        />
        {/* Training jobs (your own code on your machines) and the model packages they make. */}
        <Route path="/workspaces/:wsId/projects/:projectId/training-jobs" element={<TrainingJobs />} />
        <Route path="/workspaces/:wsId/projects/:projectId/training-jobs/new" element={<NewTrainingJob />} />
        <Route path="/workspaces/:wsId/projects/:projectId/training-jobs/:jobId" element={<TrainingJobDetail />} />
        <Route path="/workspaces/:wsId/model-packages" element={<ModelPackages />} />
        <Route path="/workspaces/:wsId/model-packages/:packageId" element={<ModelPackageDetail />} />
        {/* Settings hub; sub-pages by slug (see SettingsHub). */}
        <Route path="/workspaces/:wsId/settings" element={<SettingsRoute />} />
        <Route path="/workspaces/:wsId/settings/:settingsTab" element={<SettingsRoute />} />
        {/* Platform admin and account hubs. */}
        <Route path="/admin" element={<Redirect to="/admin/users" />} />
        <Route path="/account/profile" element={<Redirect to="/account" />} />
        {/* Old URLs keep working (spec section 3). */}
        <Route path="/workspaces/:wsId/home" element={<Redirect to="/workspaces/:wsId" />} />
        <Route path="/runs/:runId/results" element={<Redirect to="/runs/:runId" search={{ tab: "leaderboard" }} />} />
        <Route path="/workspaces/:wsId/approvals" element={<Redirect to="/workspaces/:wsId/models" search={{ tab: "approvals" }} />} />
        <Route path="/workspaces/:wsId/lineage" element={<Redirect to="/workspaces/:wsId/models" search={{ tab: "lineage" }} />} />
        <Route path="/workspaces/:wsId/monitoring" element={<Redirect to="/workspaces/:wsId/deployments" search={{ tab: "health" }} />} />
        <Route path="/workspaces/:wsId/drift" element={<Redirect to="/workspaces/:wsId/deployments" search={{ tab: "health" }} />} />
        <Route path="/workspaces/:wsId/scheduled-reports" element={<Redirect to="/workspaces/:wsId/subscriptions" />} />
        {Object.entries(LEGACY_SETTINGS_REDIRECTS).map(([suffix, { section, hash }]) => (
          <Route
            key={suffix}
            path={`/workspaces/:wsId${suffix}`}
            element={<Redirect to={settingsPath(':wsId', section)} hash={hash} />}
          />
        ))}
        <Route path="/workspaces/:wsId/audit-logs" element={<WorkspaceAuditLogs />} />
        {/* Home (role home per persona); the Projects list moved to /projects. */}
        <Route path="/workspaces/:wsId" element={<WorkspaceHome />} />
        <Route path="/workspaces/:wsId/projects" element={<WorkspaceDetail />} />
        <Route
          path="/workspaces/:wsId/projects/:projectId"
          element={<ProjectDetail />}
        />
        <Route
          path="/workspaces/:wsId/projects/:projectId/experiments/new"
          element={<NewExperiment />}
        />
        {/* Sub-project B — Pipeline Studio visual drag & drop editor. */}
        <Route
          path="/workspaces/:wsId/projects/:projectId/pipeline-studio"
          element={<PipelineStudioList />}
        />
        <Route
          path="/workspaces/:wsId/projects/:projectId/pipeline-studio/:specId"
          element={<PipelineStudio />}
        />
        <Route
          path="/workspaces/:wsId/projects/:projectId/experiments/:experimentId"
          element={<ExperimentDetail />}
        />
        <Route path="/runs/:runId" element={<RunDetail />} />
        <Route
          path="/runs/:runId/trials/:trialId"
          element={<TrialRoute />}
        />
        <Route path="/runs/:runId/compare" element={<Redirect to="/runs/:runId" search={{ tab: 'compare' }} />} />
        <Route path="/runs/:runId/model-card" element={<ModelCard />} />
        <Route
          path="/workspaces/:wsId/datasets/:dataSourceId/profile"
          element={<DataProfile />}
        />
        <Route path="/workspaces/:wsId/image-sources/:sourceId" element={<ImageSource />} />
        <Route path="/runs/:runId/forecast" element={<Redirect to="/runs/:runId" search={{ tab: 'forecast' }} />} />
        <Route path="/workspaces/:wsId/deployments" element={<Deployments />} />
        <Route path="/deployments/:deploymentId" element={<DeploymentDetail />} />
        <Route path="/account" element={<AccountSettings />} />
        <Route path="/evidence/verify" element={<EvidenceVerify />} />
        <Route path="/device" element={<DeviceApprove />} />
        <Route path="/workspaces/:wsId/notebook-servers" element={<NotebookServers />} />
        <Route path="/account/api-keys" element={<Redirect to="/account" search={{ tab: 'api-keys' }} />} />
        <Route path="/admin/audit" element={<Redirect to="/admin/users" search={{ tab: 'audit' }} />} />
        <Route path="/admin/users" element={<AdminUsers />} />
        <Route path="/workspaces/:wsId/use-cases" element={<UseCaseTemplates />} />
        <Route path="/workspaces/:wsId/start" element={<StartFlow />} />
        {/* Phase 7 — model registry. */}
        <Route
          path="/workspaces/:wsId/models"
          element={<RegisteredModels />}
        />
        <Route
          path="/workspaces/:wsId/models/:modelId"
          element={<RegisteredModelDetail />}
        />
        {/* Phase 8 — notebooks (project-scoped). */}
        <Route
          path="/workspaces/:wsId/projects/:projectId/notebooks"
          element={<Notebooks />}
        />
        <Route
          path="/workspaces/:wsId/projects/:projectId/notebooks/:notebookId"
          element={<NotebookEditor />}
        />
        {/* collab-notebooks: the live, shared view of a notebook. */}
        <Route
          path="/workspaces/:wsId/projects/:projectId/notebooks/:notebookId/live"
          element={<NotebookCollab />}
        />
        {/* Phase 11 — statistical analyses. */}
        <Route
          path="/workspaces/:wsId/projects/:projectId/analyses"
          element={<Analyses />}
        />
        {/* Phase 14 — queue + worker admin. */}
        <Route path="/admin/queues" element={<Redirect to="/admin/users" search={{ tab: 'queues' }} />} />
        {/* Phase 4 — secrets / connections / git / datasets. */}
        <Route path="/workspaces/:wsId/datasets" element={<AllDatasets />} />
        <Route path="/workspaces/:wsId/explore" element={<Explore />} />
        <Route path="/workspaces/:wsId/science" element={<Science />} />
        <Route path="/workspaces/:wsId/requests" element={<Requests />} />
        <Route path="/workspaces/:wsId/prepare" element={<PrepareData />} />
        <Route path="/workspaces/:wsId/prepare/:dataSourceId" element={<PrepareData />} />
        <Route path="/workspaces/:wsId/customers" element={<Customers />} />
        <Route path="/workspaces/:wsId/labeling" element={<Labeling />} />
        <Route path="/workspaces/:wsId/labeling/:projectId" element={<LabelingProject />} />
        <Route path="/workspaces/:wsId/feature-store" element={<FeatureStore />} />
        <Route path="/workspaces/:wsId/inbox" element={<Inbox />} />
        <Route path="/workspaces/:wsId/rag" element={<RagOps />} />
        <Route path="/workspaces/:wsId/catalog" element={<Catalog />} />
        <Route path="/workspaces/:wsId/transforms" element={<Transforms />} />
        <Route path="/workspaces/:wsId/queries" element={<Queries />} />
        <Route
          path="/workspaces/:wsId/datasets/:dataSourceId"
          element={<Datasets />}
        />
      </Route>
      <Route path="*" element={<NotFound />} />
    </Routes>
    </Suspense>
  );
}
