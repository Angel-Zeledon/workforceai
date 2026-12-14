import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { i18n } from '@/i18n';
import { CommandPalette } from './CommandPalette';
import { buildCommands, type PaletteContext } from './CommandPalette.helpers';

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function renderPalette() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  qc.setQueryData(['projects', 'w1'], []);
  return render(
    <QueryClientProvider client={qc}>
    <MemoryRouter initialEntries={['/']}>
      <button type="button">Trigger</button>
      <Routes>
        <Route
          path="*"
          element={
            <>
              <CommandPalette level="workspace" wsId="w1" workspaceName="Studio demo" />
              <Where />
            </>
          }
        />
      </Routes>
    </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('CommandPalette accessibility', () => {
  it('is a named modal dialog with a labelled combobox and listbox', async () => {
    const user = userEvent.setup();
    renderPalette();
    await user.keyboard('{Control>}k{/Control}');
    const dialog = screen.getByRole('dialog', { name: 'Command palette' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    const input = screen.getByRole('combobox', { name: 'Search pages and commands' });
    expect(input).toHaveFocus();
    const listbox = screen.getByRole('listbox', { name: 'Results' });
    expect(input).toHaveAttribute('aria-controls', listbox.id);
    expect(input).toHaveAttribute('aria-expanded', 'true');
    const options = screen.getAllByRole('option');
    expect(options[0]).toHaveAttribute('aria-selected', 'true');
    expect(input).toHaveAttribute('aria-activedescendant', options[0].id);
    expect(screen.getByRole('status')).toHaveTextContent(`${options.length} results`);
  });

  it('moves the active option with arrow keys and invokes it with Enter', async () => {
    const user = userEvent.setup();
    renderPalette();
    await user.keyboard('{Control>}k{/Control}');
    const input = screen.getByRole('combobox');
    await user.keyboard('{ArrowDown}');
    const options = screen.getAllByRole('option');
    expect(options[1]).toHaveAttribute('aria-selected', 'true');
    expect(input).toHaveAttribute('aria-activedescendant', options[1].id);
    await user.type(input, 'drift');
    await user.keyboard('{Enter}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('/workspaces/w1/deployments');
  });

  it('announces an empty result and keeps Tab inside', async () => {
    const user = userEvent.setup();
    renderPalette();
    await user.keyboard('{Control>}k{/Control}');
    const input = screen.getByRole('combobox');
    await user.type(input, 'zzzzqqq');
    expect(input).toHaveAttribute('aria-expanded', 'false');
    expect(input).not.toHaveAttribute('aria-activedescendant');
    expect(screen.getByRole('status')).toHaveTextContent('0 results');
    await user.tab();
    expect(input).toHaveFocus();
  });

  it('returns focus to the opener on Escape', async () => {
    const user = userEvent.setup();
    renderPalette();
    const trigger = screen.getByRole('button', { name: 'Trigger' });
    trigger.focus();
    await user.keyboard('{Control>}k{/Control}');
    expect(screen.getByRole('combobox')).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
});

describe('buildCommands (from the route registry)', () => {
  const t = i18n.getFixedT('en', 'nav');
  const base: PaletteContext = {
    level: 'project',
    wsId: 'w1',
    projectId: 'p1',
    workspaceName: 'Studio demo',
    projectName: 'Juice demo',
    isSuperuser: false,
    projects: [
      { id: 'p1', name: 'Juice demo' },
      { id: 'p2', name: 'Churn 2026' },
    ],
  };
  const byLabel = (cmds: ReturnType<typeof buildCommands>, label: string) => cmds.find((c) => c.label === label);

  it('starts with the nav of the level, then Settings', () => {
    const cmds = buildCommands(base, t);
    // nav-personas: every sidebar item in the default group order, then Settings.
    const labels = cmds.map((c) => c.label);
    expect(labels.slice(0, 4)).toEqual(['Home', 'Inbox', 'Requests', 'Datasets']);
    for (const name of ['Ask a question', 'SQL', 'Dashboards', 'Recipes', 'Runs', 'LLM gateway', 'Agents', 'Models', 'Endpoints', 'Workflows', 'Settings']) {
      expect(labels, name).toContain(name);
    }
    expect(labels.indexOf('Settings')).toBeGreaterThan(labels.indexOf('Workflows'));
    expect(byLabel(cmds, 'Datasets')?.to).toBe('/workspaces/w1/datasets?project=p1');
    expect(byLabel(cmds, 'Datasets')?.hint).toBe('Juice demo');
    expect(byLabel(cmds, 'Settings')?.hint).toBe('Studio demo');
  });

  it('lists the other pages with their parent as hint, and the other projects', () => {
    const cmds = buildCommands(base, t);
    expect(byLabel(cmds, 'Quick train wizard')).toMatchObject({
      to: '/workspaces/w1/projects/p1/experiments/new',
      hint: 'Recipes',
    });
    expect(byLabel(cmds, 'Members')).toMatchObject({ to: '/workspaces/w1/settings/members', hint: 'Settings' });
    expect(byLabel(cmds, 'Health')).toMatchObject({ to: '/workspaces/w1/deployments?project=p1&tab=health', hint: 'Endpoints' });
    expect(byLabel(cmds, 'Churn 2026')).toMatchObject({ to: '/workspaces/w1/projects/p2', hint: 'Project' });
    expect(byLabel(cmds, 'API keys')?.to).toBe('/account?tab=api-keys');
    // Entity pages (a run, a model) and the current project are not listed.
    expect(cmds.some((c) => c.to?.includes(':'))).toBe(false);
    expect(cmds.filter((c) => c.label === 'Juice demo')).toHaveLength(0);
    // No duplicate targets.
    expect(new Set(cmds.map((c) => c.to)).size).toBe(cmds.length);
  });

  it('platform admin pages only for superusers', () => {
    const at = (ctx: PaletteContext, to: string) => buildCommands(ctx, t).find((c) => c.to === to);
    expect(at(base, '/admin/users?tab=audit')).toBeUndefined();
    expect(at({ ...base, isSuperuser: true }, '/admin/users?tab=audit')?.label).toBe('Audit log');
  });

  it('the workspace audit log is only for workspace admins and superusers', () => {
    const to = '/workspaces/w1/audit-logs';
    const at = (ctx: PaletteContext) => buildCommands(ctx, t).find((c) => c.to === to);
    expect(at(base)).toBeUndefined();
    expect(at({ ...base, isWorkspaceAdmin: true })?.label).toBe('Audit log');
    expect(at({ ...base, isSuperuser: true })?.label).toBe('Audit log');
  });

  it('without a workspace only global and account pages remain', () => {
    const cmds = buildCommands({ level: 'global', isSuperuser: false }, t);
    expect(cmds.map((c) => c.to)).toEqual(['/', '/account', '/evidence/verify', '/device', '/account?tab=api-keys']);
  });
});
