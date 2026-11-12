import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';

// One smoke test per page group: every page renders the shared PageHeader
// (an h1 inside a <header>) with its title, even with empty API data.
vi.mock('@/api/client', () => {
  const respond = (url: string) => {
    const wrapped = /schedules|webhooks|experiment-templates/.test(url);
    return Promise.resolve({ data: wrapped ? { items: [] } : [] });
  };
  return {
    api: {
      get: (url: string) => respond(url),
      post: () => Promise.resolve({ data: {} }),
      delete: () => Promise.resolve({ data: {} }),
    },
    errorMessage: (e: unknown) => String(e),
  };
});

import { Schedules } from './Schedules';
import { Webhooks } from './Webhooks';
import { ExperimentTemplates } from './ExperimentTemplates';
import { Secrets } from './Secrets';
import { Approvals } from './Approvals';
import { QueueAdmin } from './QueueAdmin';
import { Workspaces } from './Workspaces';

function renderAt(el: ReactElement, path: string, route: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={el} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const CASES: [string, ReactElement, string, string, RegExp][] = [
  ['Schedules', <Schedules />, '/workspaces/ws-1/schedules', '/workspaces/:workspaceId/schedules', /^Schedules$/],
  ['Webhooks', <Webhooks />, '/workspaces/ws-1/webhooks', '/workspaces/:workspaceId/webhooks', /^Webhooks$/],
  [
    'ExperimentTemplates',
    <ExperimentTemplates />,
    '/workspaces/ws-1/templates',
    '/workspaces/:workspaceId/templates',
    /^Experiment templates$/,
  ],
  ['Secrets', <Secrets />, '/workspaces/ws-1/secrets', '/workspaces/:wsId/secrets', /^Secrets$/],
  ['Approvals', <Approvals />, '/workspaces/ws-1/approvals', '/workspaces/:wsId/approvals', /^Approvals$/],
  ['QueueAdmin', <QueueAdmin />, '/admin/queues', '/admin/queues', /^Queues & workers$/],
  ['Workspaces', <Workspaces />, '/', '/', /^Workspaces$/],
];

describe('PageHeader on the density-pass pages', () => {
  it.each(CASES)('%s renders a PageHeader title', async (_name, el, path, route, title) => {
    renderAt(el, path, route);
    const h1 = await screen.findByRole('heading', { level: 1, name: title });
    expect(h1.closest('header')).not.toBeNull();
  });
});
