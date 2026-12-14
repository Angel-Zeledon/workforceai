/** Shared setup of the onboarding component tests. */
import type { ReactElement } from 'react';
import { vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { PersonaProgress } from '@/api/onboardingPersonas';

export const guideApi = vi.hoisted(() => ({
  get: vi.fn(),
  patch: vi.fn(),
  samplePack: vi.fn(),
  members: vi.fn(),
}));

export function progress(over: Partial<PersonaProgress> = {}): PersonaProgress {
  const keys = ['source', 'check', 'transform', 'workflow', 'schedule', 'features'];
  const steps = keys.map((key, i) => ({ key, count: i === 0 ? 1 : 0, done: i === 0, skipped: false }));
  return {
    persona: 'de',
    steps,
    done: 1,
    total: 6,
    complete: false,
    next_step: 'check',
    dismissed: false,
    tours: {},
    sample_pack: null,
    refs: { first_project_id: null, first_pipeline_spec_id: null, succeeded_run_id: null },
    ...over,
  };
}

/** The app shell is not needed: a query client holding the person's persona, at `/workspaces/w1/...`. */
export function shell(ui: ReactElement, persona: string[] | null = ['de'], path = '/workspaces/w1/page') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  qc.setQueryData(['me', 'ui-state'], persona ? { 'ui.persona': { personas: persona } } : {});
  return {
    qc,
    ui: (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/workspaces/:wsId/*" element={ui} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    ),
  };
}
