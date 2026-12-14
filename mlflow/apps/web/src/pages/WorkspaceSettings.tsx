/**
 * /workspaces/:wsId/settings[/:settingsTab] — workspace Settings hub.
 *
 * One shell (header + sub-nav) around the former stand-alone settings pages,
 * which now render as sections without their own header or breadcrumb.
 * Sub-nav: a vertical list from `md`, a select below (375px friendly).
 * Sub-areas inside a section are addressed by hash (`#llm`).
 *
 * Admin configuration only (nav-personas): Knowledge, Metrics, Costs,
 * Automation and Templates are workspace pages in the sidebar now; their old
 * URLs redirect there (`MOVED_SETTINGS_SECTIONS`).
 */
import { AccessGroupsCard } from '@/components/access/AccessGroupsCard';
import { WithHelp } from '@/components/ui/HelpTip';
import { Suspense, lazy, useEffect, type ReactNode } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { PageHeader } from '@/components/ui/PageHeader';
import { WorkspaceDangerZone } from '@/components/WorkspaceDangerZone';
import { WorkspaceOwnership } from '@/components/WorkspaceOwnership';
import {
  MOVED_SETTINGS_SECTIONS,
  SETTINGS_GROUPS,
  SETTINGS_SECTION_LABELS,
  isSettingsSection,
  settingsPath,
  type SettingsSection,
} from '@/nav/settingsSections';

const AdminWorkspace = lazy(() => import('@/pages/AdminWorkspace').then((m) => ({ default: m.AdminWorkspace })));
const WorkspaceMembers = lazy(() => import('@/pages/WorkspaceMembers').then((m) => ({ default: m.WorkspaceMembers })));
const UsagePlan = lazy(() => import('@/pages/UsagePlan').then((m) => ({ default: m.UsagePlan })));
const WorkspaceRoles = lazy(() => import('@/pages/WorkspaceRoles').then((m) => ({ default: m.WorkspaceRoles })));
const WorkspaceIdentity = lazy(() => import('@/pages/WorkspaceIdentity').then((m) => ({ default: m.WorkspaceIdentity })));
const WorkspaceSecurity = lazy(() => import('@/pages/WorkspaceSecurity').then((m) => ({ default: m.WorkspaceSecurity })));
const Connections = lazy(() => import('@/pages/Connections').then((m) => ({ default: m.Connections })));
const Secrets = lazy(() => import('@/pages/Secrets').then((m) => ({ default: m.Secrets })));
const AdminIntegrations = lazy(() => import('@/pages/AdminIntegrations').then((m) => ({ default: m.AdminIntegrations })));
const LLMSettings = lazy(() => import('@/pages/LLMSettings').then((m) => ({ default: m.LLMSettings })));
const Webhooks = lazy(() => import('@/pages/Webhooks').then((m) => ({ default: m.Webhooks })));
const GitRepositories = lazy(() => import('@/pages/GitRepositories').then((m) => ({ default: m.GitRepositories })));
const ValidationSettingsCard = lazy(() => import('@/components/ValidationSettingsCard').then((m) => ({ default: m.ValidationSettingsCard })));
const ApprovalSettingsCard = lazy(() => import('@/components/ApprovalSettingsCard').then((m) => ({ default: m.ApprovalSettingsCard })));
const AutodocTemplateCard = lazy(() => import('@/components/automl/AutodocTemplateCard').then((m) => ({ default: m.AutodocTemplateCard })));
const TrustedInstallationsCard = lazy(() => import('@/components/govern2/TrustedInstallationsCard').then((m) => ({ default: m.TrustedInstallationsCard })));
const AuditStreamsCard = lazy(() => import('@/components/govern2/AuditStreamsCard').then((m) => ({ default: m.AuditStreamsCard })));
const CatalogConnectionsCard = lazy(() => import('@/components/govern2/CatalogConnectionsCard').then((m) => ({ default: m.CatalogConnectionsCard })));
const PublicLinksCard = lazy(() => import('@/components/PublicLinksCard').then((m) => ({ default: m.PublicLinksCard })));
const ComputeAgents = lazy(() => import('@/pages/ComputeAgents').then((m) => ({ default: m.ComputeAgents })));
const ComputePools = lazy(() => import('@/pages/ComputePools').then((m) => ({ default: m.ComputePools })));
const TrainingEnvironments = lazy(() =>
  import('@/pages/TrainingEnvironments').then((m) => ({ default: m.TrainingEnvironments })),
);
const DeployTargets = lazy(() => import('@/pages/DeployTargets').then((m) => ({ default: m.DeployTargets })));
const ServingRuntimes = lazy(() => import('@/pages/ServingRuntimes').then((m) => ({ default: m.ServingRuntimes })));
const Clients = lazy(() => import('@/pages/Clients').then((m) => ({ default: m.Clients })));

/** A sub-area of a section, addressable by `#id`. */
function Area({ id, children }: { id: string; children: ReactNode }) {
  return (
    <div id={id} className="scroll-mt-20">
      {children}
    </div>
  );
}

function SectionBody({ section, wsId }: { section: SettingsSection; wsId: string }) {
  switch (section) {
    case 'general':
      return (
        <div className="space-y-8">
          <AdminWorkspace />
          <Area id="approvals">
            <ApprovalSettingsCard />
          </Area>
          <WorkspaceOwnership wsId={wsId} />
          <Area id="validation">
            <ValidationSettingsCard />
          </Area>
          <Area id="autodoc">
            <AutodocTemplateCard wsId={wsId} />
          </Area>
          <WorkspaceDangerZone wsId={wsId} />
        </div>
      );
    case 'members':
      return <WorkspaceMembers />;
    case 'roles':
      return (
        <div className="space-y-8">
          <WorkspaceRoles />
          <AccessGroupsCard />
        </div>
      );
    case 'identity':
      return <WorkspaceIdentity />;
    case 'usage':
      return <UsagePlan />;
    case 'security':
      return (
        <div className="space-y-10">
          <WorkspaceSecurity />
          <Area id="audit-streams">
            <AuditStreamsCard />
          </Area>
        </div>
      );
    case 'connections':
      return (
        <div className="space-y-10">
          <Area id="connections">
            <Connections />
          </Area>
          <Area id="secrets">
            <Secrets />
          </Area>
        </div>
      );
    case 'integrations':
      return (
        <div className="space-y-10">
          <Area id="overview">
            <AdminIntegrations />
          </Area>
          <Area id="llm">
            <LLMSettings />
          </Area>
          <Area id="webhooks">
            <Webhooks />
          </Area>
          <Area id="git">
            <GitRepositories />
          </Area>
          <Area id="sharing">
            <PublicLinksCard />
          </Area>
          <Area id="transfers">
            <TrustedInstallationsCard />
          </Area>
          <Area id="catalogs">
            <CatalogConnectionsCard />
          </Area>
        </div>
      );
    case 'compute':
      return (
        <div className="space-y-10">
          <Area id="agents">
            <ComputeAgents />
          </Area>
          <Area id="pools">
            <ComputePools />
          </Area>
          <Area id="serving">
            <ServingRuntimes />
          </Area>
          <Area id="targets">
            <DeployTargets />
          </Area>
        </div>
      );
    case 'environments':
      return <TrainingEnvironments />;
    case 'clients':
      return <Clients />;
  }
}

export function WorkspaceSettings() {
  const { wsId = '', settingsTab } = useParams<{ wsId: string; settingsTab?: string }>();
  const { t } = useTranslation('settings');
  const { t: tn } = useTranslation('nav');
  const navigate = useNavigate();
  const { hash } = useLocation();
  const section: SettingsSection = isSettingsSection(settingsTab) ? settingsTab : 'general';
  const label = (s: SettingsSection) => tn(`crumbs.${SETTINGS_SECTION_LABELS[s]}` as 'crumbs.general');

  // Scroll to the sub-area named by the hash once the lazy section has mounted.
  useEffect(() => {
    if (!hash) return;
    const id = hash.slice(1);
    const timer = window.setInterval(() => {
      const el = document.getElementById(id);
      if (el) {
        el.scrollIntoView?.({ block: 'start' });
        window.clearInterval(timer);
      }
    }, 100);
    const stop = window.setTimeout(() => window.clearInterval(timer), 3000);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(stop);
    };
  }, [hash, section]);

  return (
    <div className="space-y-5">
      <PageHeader title={<WithHelp id="account.settingsHub">{t('hub.title')}</WithHelp>} meta={<span>{t('hub.subtitle')}</span>} />

      <div className="flex flex-col gap-5 md:flex-row md:gap-8">
        <div className="md:hidden">
          <label htmlFor="settings-section" className="field">
            {t('hub.sectionPicker')}
          </label>
          <select
            id="settings-section"
            className="input w-full"
            value={section}
            onChange={(e) => navigate(settingsPath(wsId, e.target.value as SettingsSection))}
          >
            {SETTINGS_GROUPS.map((g) => (
              <optgroup key={g.id} label={tn(`settingsGroups.${g.id}`)}>
                {g.sections.map((s) => (
                  <option key={s} value={s}>
                    {label(s)}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </div>

        <nav aria-label={t('hub.sectionsLabel')} className="hidden w-52 shrink-0 md:block">
          {SETTINGS_GROUPS.map((g) => (
            <div key={g.id} className="mb-4">
              <h2 className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
                {tn(`settingsGroups.${g.id}`)}
              </h2>
              <ul className="space-y-0.5">
                {g.sections.map((s) => (
                  <li key={s}>
                    <Link
                      to={settingsPath(wsId, s)}
                      aria-current={s === section ? 'page' : undefined}
                      className={
                        s === section
                          ? 'block rounded-md bg-accent-50 px-3 py-2 text-sm font-medium text-accent-700 dark:bg-accent-950/40 dark:text-accent-300'
                          : 'block rounded-md px-3 py-2 text-sm text-ink-600 hover:bg-ink-100 dark:text-ink-300 dark:hover:bg-ink-800'
                      }
                    >
                      {label(s)}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
          <MovedOut wsId={wsId} />
        </nav>

        <div className="min-w-0 flex-1">
          <Suspense fallback={<div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>}>
            <SectionBody section={section} wsId={wsId} />
          </Suspense>
        </div>
      </div>
    </div>
  );
}

/** Links to the places that left Settings, so old habits still find them. */
const MOVED_LINKS: readonly { slug: keyof typeof MOVED_SETTINGS_SECTIONS; section: string }[] = [
  { slug: 'knowledge', section: 'knowledge' },
  { slug: 'metrics', section: 'metrics' },
  { slug: 'costs', section: 'costs' },
  { slug: 'automation', section: 'schedules' },
  { slug: 'templates', section: 'templates' },
];

function MovedOut({ wsId }: { wsId: string }) {
  const { t } = useTranslation('nav');
  return (
    <div className="mt-2 border-t border-ink-100 px-3 pt-3 dark:border-ink-800">
      <h2 className="text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
        {t('settingsGroups.movedTitle')}
      </h2>
      <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">{t('settingsGroups.movedBody')}</p>
      <ul className="mt-1.5 space-y-0.5">
        {MOVED_LINKS.map((m) => (
          <li key={m.slug}>
            <Link
              to={`/workspaces/${wsId}${MOVED_SETTINGS_SECTIONS[m.slug]!.to}`}
              className="inline-flex items-center gap-1 text-xs font-medium text-accent-700 hover:underline dark:text-accent-400"
            >
              <ArrowRight size={12} aria-hidden />
              {t(`sections.${m.section}` as 'sections.home')}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
