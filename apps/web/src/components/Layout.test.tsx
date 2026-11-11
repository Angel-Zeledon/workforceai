import { beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { Layout } from './Layout';
import { useAuthStore } from '@/state/auth';

function setup(path: string, superuser = false) {
  localStorage.clear();
  useAuthStore.setState({
    accessToken: null,
    refreshToken: null,
    user: {
      id: 'u1',
      email: 'a@b.co',
      display_name: 'Ann',
      is_superuser: superuser,
    } as never,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="*" element={<div>PAGE</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const rail = () => within(screen.getByRole('navigation', { name: 'Main' }));

describe('<Layout>', () => {
  beforeEach(() => localStorage.clear());

  it('without a workspace shows only workspaces + API keys', () => {
    setup('/');
    expect(rail().getByRole('link', { name: 'Workspaces' })).toBeInTheDocument();
    expect(rail().getByRole('link', { name: 'API keys' })).toBeInTheDocument();
    expect(rail().queryByRole('link', { name: 'Datasets' })).toBeNull();
    expect(rail().queryByRole('link', { name: 'Audit log' })).toBeNull();
  });

  it('with a workspace shows workspace destinations with labels and active state', () => {
    setup('/workspaces/w1/datasets');
    for (const name of ['Dashboard', 'Projects', 'Datasets', 'Deployments', 'Admin']) {
      expect(rail().getByRole('link', { name })).toHaveAttribute('title', name);
    }
    expect(rail().getByRole('link', { name: 'Datasets' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(rail().getByRole('link', { name: 'Projects' })).not.toHaveAttribute(
      'aria-current',
    );
  });

  it('superusers see platform admin destinations', () => {
    setup('/', true);
    for (const name of ['Platform users', 'Audit log', 'Queues & workers']) {
      expect(rail().getByRole('link', { name })).toBeInTheDocument();
    }
  });

  it('user menu: theme options are named, legal links present, Escape closes', () => {
    setup('/');
    const btn = screen.getByRole('button', { name: 'Account menu' });
    fireEvent.click(btn);
    for (const name of ['Light', 'Dark', 'System']) {
      expect(screen.getByRole('radio', { name })).toBeInTheDocument();
    }
    expect(screen.getByRole('link', { name: 'Terms' })).toHaveAttribute(
      'href',
      '/legal/terms',
    );
    expect(screen.getByRole('link', { name: 'Privacy' })).toHaveAttribute(
      'href',
      '/legal/privacy',
    );
    expect(screen.getByRole('link', { name: 'Cookies' })).toHaveAttribute(
      'href',
      '/legal/cookies',
    );
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('link', { name: 'Terms' })).toBeNull();
    expect(btn).toHaveFocus();
  });

  it('mobile drawer lists labelled destinations and closes on Escape and backdrop', () => {
    setup('/workspaces/w1');
    fireEvent.click(screen.getByRole('button', { name: 'Open navigation' }));
    const drawer = within(screen.getByRole('dialog', { name: 'Navigation' }));
    expect(drawer.getByText('Datasets')).toBeInTheDocument();
    expect(drawer.getByText('API keys')).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByTestId('mobile-drawer')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Open navigation' }));
    fireEvent.click(screen.getByTestId('drawer-backdrop'));
    expect(screen.queryByTestId('mobile-drawer')).toBeNull();
  });

  it('mobile drawer closes after navigating', () => {
    setup('/workspaces/w1');
    fireEvent.click(screen.getByRole('button', { name: 'Open navigation' }));
    fireEvent.click(
      within(screen.getByRole('dialog', { name: 'Navigation' })).getByText('Datasets'),
    );
    expect(screen.queryByTestId('mobile-drawer')).toBeNull();
  });
});
