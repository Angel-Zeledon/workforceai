import { vi } from 'vitest';
import '@testing-library/jest-dom/vitest';

// jsdom has no layout: its window.scrollTo only logs "Not implemented".
// Route changes scroll to the top (ScrollToTop), so stub it once here.
Object.defineProperty(globalThis, 'scrollTo', { value: () => {}, writable: true, configurable: true });

// Pages that show where a dataset comes from ask the API for it. Unit tests have no server:
// a real request would fail in the background and disturb tests that mock the other APIs.
// A test that cares mocks '@/api/dataprep' itself.
vi.mock('@/api/dataprep', async (importOriginal) => {
  const actual = await importOriginal<{ dataPrepApi: Record<string, unknown> }>();
  return {
    ...actual,
    dataPrepApi: {
      ...actual.dataPrepApi,
      derivation: () => Promise.resolve({ derived: false, dependents: [], upstream: [] }),
    },
  };
});

// DIAGNOSTIC (temporary): name the requests nobody mocked.
import { api as __api } from '@/api/client';
__api.interceptors.request.use((c) => {
  console.error('UNMOCKED-REQ', c.method, c.url);
  return c;
});
