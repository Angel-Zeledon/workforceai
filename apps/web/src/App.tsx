import { lazy, Suspense } from 'react';
import { Route, Routes, useLocation } from 'react-router-dom';
import { AuthGate, GuestOnly } from '@/components/AuthGate';
import { BootstrapGate } from '@/components/BootstrapGate';
import { AppErrorBoundary } from '@/components/AppErrorBoundary';
import { SessionSync } from '@/components/SessionSync';
import { DocumentTitle, ScrollToTop } from '@/components/RouteEffects';
import { NotFound } from '@/pages/NotFound';
import { Layout } from '@/components/Layout';
import { Setup } from '@/pages/Setup';
import { Login } from '@/pages/Login';
import { Signup } from '@/pages/Signup';
import { ForgotPassword } from '@/pages/ForgotPassword';
import { ResetPassword } from '@/pages/ResetPassword';
import { VerifyEmail } from '@/pages/VerifyEmail';
import { VerifiedGate } from '@/components/VerifiedGate';
import { CookieNotice } from '@/components/CookieNotice';
import { FullPageLoader } from '@/components/FullPageState';

// Route-level code splitting: auth pages, the shell and 404 stay eager so
// the first paint of /login and /setup needs no extra round trip.
const Terms = lazy(() => import('@/legal/Terms').then((m) => ({ default: m.Terms })));
const Privacy = lazy(() => import('@/legal/Privacy').then((m) => ({ default: m.Privacy })));
const Cookies = lazy(() => import('@/legal/Cookies').then((m) => ({ default: m.Cookies })));
const Workspaces = lazy(() => import('@/pages/Workspaces').then((m) => ({ default: m.Workspaces })));
const WorkspaceDetail = lazy(() => import('@/pages/WorkspaceDetail').then((m) => ({ default: m.WorkspaceDetail })));
const ProjectDetail = lazy(() => import('@/pages/ProjectDetail').then((m) => ({ default: m.ProjectDetail })));
const NewExperiment = lazy(() => import('@/pages/NewExperiment').then((m) => ({ default: m.NewExperiment })));
const ExperimentDetail = lazy(() => import('@/pages/ExperimentDetail').then((m) => ({ default: m.ExperimentDetail })));
const RunDetail = lazy(() => import('@/pages/RunDetail').then((m) => ({ default: m.RunDetail })));
const RunResults = lazy(() => import('@/pages/RunResults').then((m) => ({ default: m.RunResults })));
const TrialDetail = lazy(() => import('@/pages/TrialDetail').then((m) => ({ default: m.TrialDetail })));
const TrialCompare = lazy(() => import('@/pages/TrialCompare').then((m) => ({ default: m.TrialCompare })));
const ModelCard = lazy(() => import('@/pages/ModelCard').then((m) => ({ default: m.ModelCard })));
const DataProfile = lazy(() => import('@/pages/DataProfile').then((m) => ({ default: m.DataProfile })));
const WorkspaceHome = lazy(() => import('@/pages/WorkspaceHome').then((m) => ({ default: m.WorkspaceHome })));
const ForecastWorkbench = lazy(() => import('@/pages/ForecastWorkbench').then((m) => ({ default: m.ForecastWorkbench })));
const DriftDashboard = lazy(() => import('@/pages/DriftDashboard').then((m) => ({ default: m.DriftDashboard })));
const Deployments = lazy(() => import('@/pages/Deployments').then((m) => ({ default: m.Deployments })));
const DeploymentDetail = lazy(() => import('@/pages/DeploymentDetail').then((m) => ({ default: m.DeploymentDetail })));
const LLMSettings = lazy(() => import('@/pages/LLMSettings').then((m) => ({ default: m.LLMSettings })));
const AccountSettings = lazy(() => import('@/pages/AccountSettings').then((m) => ({ default: m.AccountSettings })));
const ApiKeysScreen = lazy(() => import('@/pages/ApiKeysScreen').then((m) => ({ default: m.ApiKeysScreen })));
const WorkspaceMembers = lazy(() => import('@/pages/WorkspaceMembers').then((m) => ({ default: m.WorkspaceMembers })));
const UsagePlan = lazy(() => import('@/pages/UsagePlan').then((m) => ({ default: m.UsagePlan })));
const AuditLogViewer = lazy(() => import('@/pages/AuditLogViewer').then((m) => ({ default: m.AuditLogViewer })));
const AdminUsers = lazy(() => import('@/pages/AdminUsers').then((m) => ({ default: m.AdminUsers })));
const AdminWorkspace = lazy(() => import('@/pages/AdminWorkspace').then((m) => ({ default: m.AdminWorkspace })));
const AdminIntegrations = lazy(() => import('@/pages/AdminIntegrations').then((m) => ({ default: m.AdminIntegrations })));
const Schedules = lazy(() => import('@/pages/Schedules').then((m) => ({ default: m.Schedules })));
const ExperimentTemplates = lazy(() => import('@/pages/ExperimentTemplates').then((m) => ({ default: m.ExperimentTemplates })));
const UseCaseTemplates = lazy(() => import('@/pages/UseCaseTemplates').then((m) => ({ default: m.UseCaseTemplates })));
const Webhooks = lazy(() => import('@/pages/Webhooks').then((m) => ({ default: m.Webhooks })));
const QueueAdmin = lazy(() => import('@/pages/QueueAdmin').then((m) => ({ default: m.QueueAdmin })));
const Approvals = lazy(() => import('@/pages/Approvals').then((m) => ({ default: m.Approvals })));
const Notebooks = lazy(() => import('@/pages/Notebooks').then((m) => ({ default: m.Notebooks })));
const Analyses = lazy(() => import('@/pages/Analyses').then((m) => ({ default: m.Analyses })));
const RegisteredModels = lazy(() => import('@/pages/RegisteredModels').then((m) => ({ default: m.RegisteredModels })));
const RegisteredModelDetail = lazy(() => import('@/pages/RegisteredModelDetail').then((m) => ({ default: m.RegisteredModelDetail })));
const Monitoring = lazy(() => import('@/pages/Monitoring').then((m) => ({ default: m.Monitoring })));
const Lineage = lazy(() => import('@/pages/Lineage').then((m) => ({ default: m.Lineage })));
const Secrets = lazy(() => import('@/pages/Secrets').then((m) => ({ default: m.Secrets })));
const Connections = lazy(() => import('@/pages/Connections').then((m) => ({ default: m.Connections })));
const GitRepositories = lazy(() => import('@/pages/GitRepositories').then((m) => ({ default: m.GitRepositories })));
const Datasets = lazy(() => import('@/pages/Datasets').then((m) => ({ default: m.Datasets })));
const AllDatasets = lazy(() => import('@/pages/AllDatasets').then((m) => ({ default: m.AllDatasets })));
const PipelineStudioList = lazy(() => import('@/pages/PipelineStudioList').then((m) => ({ default: m.PipelineStudioList })));
const PipelineStudio = lazy(() => import('@/pages/PipelineStudio').then((m) => ({ default: m.PipelineStudio })));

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
    </AppErrorBoundary>
  );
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
      <Route path="/verify-email" element={<AuthGate><VerifyEmail /></AuthGate>} />
      <Route path="/legal/terms" element={<Terms />} />
      <Route path="/legal/privacy" element={<Privacy />} />
      <Route path="/legal/cookies" element={<Cookies />} />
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
        <Route path="/workspaces/:id" element={<WorkspaceDetail />} />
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
        <Route path="/runs/:runId/results" element={<RunResults />} />
        <Route
          path="/runs/:runId/trials/:trialId"
          element={<TrialDetail />}
        />
        <Route path="/runs/:runId/compare" element={<TrialCompare />} />
        <Route path="/runs/:runId/model-card" element={<ModelCard />} />
        <Route path="/workspaces/:wsId/home" element={<WorkspaceHome />} />
        <Route
          path="/workspaces/:wsId/datasets/:dataSourceId/profile"
          element={<DataProfile />}
        />
        <Route path="/runs/:runId/forecast" element={<ForecastWorkbench />} />
        <Route path="/workspaces/:wsId/drift" element={<DriftDashboard />} />
        <Route path="/workspaces/:wsId/deployments" element={<Deployments />} />
        <Route path="/deployments/:deploymentId" element={<DeploymentDetail />} />
        <Route path="/workspaces/:wsId/llm" element={<LLMSettings />} />
        <Route
          path="/workspaces/:wsId/members"
          element={<WorkspaceMembers />}
        />
        <Route path="/account" element={<AccountSettings />} />
        <Route path="/account/api-keys" element={<ApiKeysScreen />} />
        <Route path="/admin/audit" element={<AuditLogViewer />} />
        <Route path="/admin/users" element={<AdminUsers />} />
        <Route path="/workspaces/:wsId/admin" element={<AdminWorkspace />} />
        <Route
          path="/workspaces/:wsId/admin/integrations"
          element={<AdminIntegrations />}
        />
        <Route path="/workspaces/:wsId/billing" element={<UsagePlan />} />
        <Route path="/workspaces/:wsId/schedules" element={<Schedules />} />
        <Route path="/workspaces/:wsId/use-cases" element={<UseCaseTemplates />} />
        <Route
          path="/workspaces/:wsId/templates"
          element={<ExperimentTemplates />}
        />
        <Route path="/workspaces/:wsId/webhooks" element={<Webhooks />} />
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
        {/* Phase 10 — monitoring dashboard. */}
        <Route
          path="/workspaces/:wsId/monitoring"
          element={<Monitoring />}
        />
        {/* Phase 11 — statistical analyses. */}
        <Route
          path="/workspaces/:wsId/projects/:projectId/analyses"
          element={<Analyses />}
        />
        {/* Phase 12 — governance / approvals. */}
        <Route
          path="/workspaces/:wsId/approvals"
          element={<Approvals />}
        />
        {/* Phase 4 / 12 — lineage graph. */}
        <Route path="/workspaces/:wsId/lineage" element={<Lineage />} />
        {/* Phase 14 — queue + worker admin. */}
        <Route path="/admin/queues" element={<QueueAdmin />} />
        {/* Phase 4 — secrets / connections / git / datasets. */}
        <Route path="/workspaces/:wsId/secrets" element={<Secrets />} />
        <Route
          path="/workspaces/:wsId/connections"
          element={<Connections />}
        />
        <Route path="/workspaces/:wsId/git" element={<GitRepositories />} />
        <Route path="/workspaces/:wsId/datasets" element={<AllDatasets />} />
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
