import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useAuthStore } from '@/state/auth';
import { expectNoRawLiterals, renderPseudo } from '@/i18n/testing';
import { guideApi, progress, shell } from '@/components/onboarding/testHarness';

vi.mock('@/api/onboardingPersonas', () => ({
  personaOnboardingApi: { get: guideApi.get, patch: guideApi.patch, samplePack: guideApi.samplePack },
}));
vi.mock('@/api/uiState', () => ({ uiStateApi: { list: vi.fn().mockResolvedValue([]), put: vi.fn(), remove: vi.fn() } }));
vi.mock('@/api/endpoints', async (orig) => {
  const actual = await orig<typeof import('@/api/endpoints')>();
  return { ...actual, membersApi: { ...actual.membersApi, list: guideApi.members } };
});

import { PageTour } from '@/components/onboarding/PageTour';
import { TOURS } from '@/onboarding/tours';

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ user: { id: 'u1', email: 'a@b.co' } as never });
  guideApi.members.mockResolvedValue([{ user_id: 'u1', role: 'member' }]);
  guideApi.get.mockResolvedValue(progress());
  guideApi.patch.mockImplementation((_w: string, _p: string, body: { tours?: Record<string, 'done' | 'dismissed'> }) =>
    Promise.resolve(progress({ tours: body.tours ?? {} })),
  );
});

describe('PageTour', () => {
  it('is offered once, then walks through its cards and remembers it is done', async () => {
    render(shell(<PageTour id="datasets" />).ui);
    fireEvent.click(await screen.findByRole('button', { name: 'Start the tour' }));
    const total = TOURS.datasets.steps.length;
    const dialog = screen.getByRole('dialog', { name: 'Page tour' });
    expect(dialog).toHaveTextContent(`Step 1 of ${total}`);
    expect(dialog).toHaveTextContent('Your data lives here');
    expect(screen.getByRole('button', { name: 'Back' })).toBeDisabled();
    for (let i = 1; i < total; i++) fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(dialog).toHaveTextContent(`Step ${total} of ${total}`);
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    await waitFor(() => expect(guideApi.patch).toHaveBeenCalledWith('w1', 'de', { tours: { datasets: 'done' } }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    // not offered again
    expect(screen.queryByRole('button', { name: 'Start the tour' })).toBeNull();
  });

  it('"Not now" remembers a dismissal', async () => {
    render(shell(<PageTour id="studio" />).ui);
    fireEvent.click(await screen.findByRole('button', { name: 'Not now' }));
    await waitFor(() => expect(guideApi.patch).toHaveBeenCalledWith('w1', 'de', { tours: { studio: 'dismissed' } }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Start the tour' })).toBeNull());
  });

  it('Escape closes a running tour and remembers it', async () => {
    render(shell(<PageTour id="models" />).ui);
    fireEvent.click(await screen.findByRole('button', { name: 'Start the tour' }));
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
    await waitFor(() => expect(guideApi.patch).toHaveBeenCalledWith('w1', 'de', { tours: { models: 'dismissed' } }));
  });

  it('is not offered when the tour was seen, when no role was chosen, or to read-only members', async () => {
    guideApi.get.mockResolvedValue(progress({ tours: { datasets: 'done' } }));
    const seen = render(shell(<PageTour id="datasets" />).ui);
    await waitFor(() => expect(guideApi.get).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole('button', { name: 'Start the tour' })).toBeNull();
    seen.unmount();

    guideApi.get.mockClear();
    guideApi.get.mockResolvedValue(progress());
    const none = render(shell(<PageTour id="datasets" />, null).ui);
    await new Promise((r) => setTimeout(r, 20));
    expect(guideApi.get).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Start the tour' })).toBeNull();
    none.unmount();

    guideApi.members.mockResolvedValue([{ user_id: 'u1', role: 'viewer' }]);
    render(shell(<PageTour id="datasets" />).ui);
    await waitFor(() => expect(guideApi.members).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole('button', { name: 'Start the tour' })).toBeNull();
  });

  it('renders no raw literals', async () => {
    renderPseudo(shell(<PageTour id="rag" />).ui);
    await screen.findByRole('region');
    expectNoRawLiterals(document.body);
  });
});
