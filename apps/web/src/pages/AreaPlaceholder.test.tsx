import type { ReactElement } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { expectNoRawLiterals, renderPseudo } from '@/i18n/testing';
import { PLACEHOLDER_AREAS } from '@/nav/areas';
import { AreaPlaceholder } from './AreaPlaceholder';

vi.mock('@/pages/Knowledge', () => ({ Knowledge: () => <h2>Knowledge panel</h2> }));
vi.mock('@/components/llm/LlmPanel', () => ({ LlmPanel: ({ wsId }: { wsId: string }) => <h2>LLM panel {wsId}</h2> }));

import { KnowledgePage, LlmEndpointsPage } from './workplace/WorkplacePages';
import { RegisteredModels } from './RegisteredModels';

function at(path: string, pattern: string, el: ReactElement) {
  function Where() {
    const l = useLocation();
    return <output data-testid="where">{`${l.pathname}${l.search}`}</output>;
  }
  return (
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path={pattern} element={el} />
        <Route path="*" element={null} />
      </Routes>
      <Where />
    </MemoryRouter>
  );
}

describe('AreaPlaceholder', () => {
  it.each(PLACEHOLDER_AREAS)('%s: title, what arrives, who for, what to use today', (area) => {
    render(at('/workspaces/w1/x', '/workspaces/:wsId/x', <AreaPlaceholder area={area} />));
    expect(screen.getByRole('heading', { level: 1 })).toBeInTheDocument();
    expect(screen.getByText('Arriving in the next update')).toBeInTheDocument();
    const meanwhile = screen.getByRole('region', { name: 'What you can use today' });
    for (const link of within(meanwhile).getAllByRole('link')) expect(link.getAttribute('href')).toMatch(/^\/workspaces\/w1\//);
  });

  it('never talks about plans or upgrades, and renders no raw literals', () => {
    renderPseudo(at('/workspaces/w1/x', '/workspaces/:wsId/x', <AreaPlaceholder area="dashboards" />));
    expectNoRawLiterals(document.body, { allow: [/\/workspaces\/.*/] });
    expect(document.body.textContent ?? '').not.toMatch(/upgrade|plan\b|contact sales/i);
  });
});

describe('pages moved out of Settings and Models', () => {
  it('Knowledge is a page with an h1 and the existing panel', async () => {
    render(at('/workspaces/w1/knowledge', '/workspaces/:wsId/knowledge', <KnowledgePage />));
    expect(screen.getByRole('heading', { level: 1, name: 'Knowledge' })).toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: 'Knowledge panel' })).toBeInTheDocument();
  });

  it('the LLM gateway page gets the workspace id', async () => {
    render(at('/workspaces/w1/llm-endpoints', '/workspaces/:wsId/llm-endpoints', <LlmEndpointsPage />));
    expect(screen.getByRole('heading', { level: 1, name: 'LLM gateway' })).toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: 'LLM panel w1' })).toBeInTheDocument();
  });

  it.each([
    ['/workspaces/w1/models?tab=llms', '/workspaces/w1/llm-endpoints'],
    ['/workspaces/w1/models?tab=prompts&prompt=p1', '/workspaces/w1/prompts?prompt=p1'],
    ['/workspaces/w1/models?tab=traces&trace=t1', '/workspaces/w1/traces?trace=t1'],
    ['/workspaces/w1/models?tab=finetune', '/workspaces/w1/finetune'],
    ['/workspaces/w1/models?tab=agents', '/workspaces/w1/agents'],
  ])('old Models tab %s redirects to %s', (from, to) => {
    render(at(from, '/workspaces/:wsId/models', <RegisteredModels />));
    expect(screen.getByTestId('where')).toHaveTextContent(to);
  });
});
