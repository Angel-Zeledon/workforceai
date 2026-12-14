import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

// The sections have their own tests; here they are stubs so the shell is tested alone.
vi.mock('@/pages/AdminWorkspace', () => ({ AdminWorkspace: () => <h2>General</h2> }));
vi.mock('@/pages/WorkspaceMembers', () => ({ WorkspaceMembers: () => <h2>Members</h2> }));
vi.mock('@/pages/UsagePlan', () => ({ UsagePlan: () => <h2>Usage</h2> }));
vi.mock('@/pages/Connections', () => ({ Connections: () => <h2>Connections</h2> }));
vi.mock('@/pages/Secrets', () => ({ Secrets: () => <h2>Secrets</h2> }));
vi.mock('@/pages/AdminIntegrations', () => ({ AdminIntegrations: () => <h2>Integrations overview</h2> }));
vi.mock('@/pages/LLMSettings', () => ({ LLMSettings: () => <h2>AI assistant</h2> }));
vi.mock('@/pages/Webhooks', () => ({ Webhooks: () => <h2>Webhooks</h2> }));
vi.mock('@/pages/GitRepositories', () => ({ GitRepositories: () => <h2>Git</h2> }));
vi.mock('@/components/ApprovalSettingsCard', () => ({ ApprovalSettingsCard: () => <h2>Model approvals</h2> }));
vi.mock('@/components/ValidationSettingsCard', () => ({ ValidationSettingsCard: () => <h2>Independent validation</h2> }));
vi.mock('@/components/PublicLinksCard', () => ({ PublicLinksCard: () => <h2>Public links</h2> }));
vi.mock('@/components/govern2/TrustedInstallationsCard', () => ({ TrustedInstallationsCard: () => <h2>Trusted installations</h2> }));
vi.mock('@/components/govern2/AuditStreamsCard', () => ({ AuditStreamsCard: () => <h2>Audit streams</h2> }));
vi.mock('@/components/govern2/CatalogConnectionsCard', () => ({ CatalogConnectionsCard: () => <h2>Data catalogs</h2> }));
vi.mock('@/pages/Schedules', () => ({ Schedules: () => <h2>Schedules</h2> }));
vi.mock('@/pages/ScheduledReports', () => ({ ScheduledReports: () => <h2>Scheduled reports</h2> }));
vi.mock('@/pages/ExperimentTemplates', () => ({ ExperimentTemplates: () => <h2>Experiment templates</h2> }));

import { WorkspaceSettings } from './WorkspaceSettings';

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.pathname}</div>;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId/settings" element={<WorkspaceSettings />} />
          <Route path="/workspaces/:wsId/settings/:settingsTab" element={<WorkspaceSettings />} />
        </Routes>
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('WorkspaceSettings', () => {
  it('renders the hub header and the sub-nav with every section', async () => {
    renderAt('/workspaces/ws-1/settings');
    expect(await screen.findByRole('heading', { level: 1, name: 'Settings' })).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Settings sections' });
    for (const name of [
      'General',
      'Members',
      'Usage & limits',
      'Connections & secrets',
      'Integrations',
      'Automation',
      'Templates',
    ]) {
      expect(within(nav).getByRole('link', { name })).toBeInTheDocument();
    }
    expect(within(nav).getByRole('link', { name: 'General' })).toHaveAttribute('aria-current', 'page');
  });

  it('shows the section named in the URL without its own page header', async () => {
    renderAt('/workspaces/ws-1/settings/automation');
    expect(await screen.findByRole('heading', { level: 2, name: 'Schedules' })).toBeInTheDocument();
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
    const nav = screen.getByRole('navigation', { name: 'Settings sections' });
    expect(within(nav).getByRole('link', { name: 'Automation' })).toHaveAttribute('aria-current', 'page');
  });

  it('stacks connections and secrets, and exposes sub-areas by id', async () => {
    renderAt('/workspaces/ws-1/settings/connections');
    expect(await screen.findByRole('heading', { level: 2, name: 'Connections' })).toBeInTheDocument();
    expect(await screen.findByRole('heading', { level: 2, name: 'Secrets' })).toBeInTheDocument();
    expect(document.getElementById('secrets')).not.toBeNull();
  });

  it('falls back to General for an unknown section', async () => {
    renderAt('/workspaces/ws-1/settings/nope');
    const nav = await screen.findByRole('navigation', { name: 'Settings sections' });
    expect(within(nav).getByRole('link', { name: 'General' })).toHaveAttribute('aria-current', 'page');
  });

  it('the mobile select navigates between sections', async () => {
    renderAt('/workspaces/ws-1/settings');
    await userEvent.selectOptions(await screen.findByLabelText('Section'), 'members');
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/workspaces/ws-1/settings/members'));
  });
});
