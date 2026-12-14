import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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

import { EmptyNext } from '@/components/onboarding/EmptyNext';
import { EmptyState } from '@/components/ui/EmptyState';
import { Database } from 'lucide-react';

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ user: { id: 'u1', email: 'a@b.co' } as never });
  guideApi.members.mockResolvedValue([{ user_id: 'u1', role: 'member' }]);
  guideApi.get.mockResolvedValue(progress());
});

describe('EmptyNext', () => {
  it('says what to do next for the person\'s role, where to go and what to read', async () => {
    render(shell(<EmptyState icon={Database} title="Nothing here" description="Empty." extra={<EmptyNext wsId="w1" />} />).ui);
    const block = await screen.findByTestId('empty-next');
    expect(within(block).getByText('Next for you: Add data checks')).toBeInTheDocument();
    expect(within(block).getByRole('link', { name: 'Go' })).toHaveAttribute('href', '/workspaces/w1/datasets');
    expect(within(block).getByRole('link', { name: /Learn how/ }).getAttribute('href')).toMatch(
      /\/courses\/data-engineer\/quality\/checks-and-quarantine$/,
    );
  });

  it('offers the sample pack until one was loaded', async () => {
    guideApi.samplePack.mockResolvedValue({ persona: 'de', items: [], progress: progress({ sample_pack: { at: 'x', items: [] } }) });
    render(shell(<EmptyNext wsId="w1" />).ui);
    fireEvent.click(await screen.findByRole('button', { name: 'Load the sample' }));
    await waitFor(() => expect(guideApi.samplePack).toHaveBeenCalledWith('w1', 'de', 'en'));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Load the sample' })).toBeNull());
  });

  it('shows nothing without a chosen role, once the start is complete, or for read-only members', async () => {
    const none = render(shell(<EmptyNext wsId="w1" />, null).ui);
    await new Promise((r) => setTimeout(r, 20));
    expect(none.container).toBeEmptyDOMElement();
    none.unmount();
    guideApi.get.mockResolvedValue(progress({ complete: true, next_step: null }));
    const done = render(shell(<EmptyNext wsId="w1" />).ui);
    await waitFor(() => expect(guideApi.get).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(done.container).toBeEmptyDOMElement();
    done.unmount();
    guideApi.get.mockResolvedValue(progress());
    guideApi.members.mockResolvedValue([{ user_id: 'u1', role: 'viewer' }]);
    const ro = render(shell(<EmptyNext wsId="w1" />).ui);
    await waitFor(() => expect(guideApi.members).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(ro.container).toBeEmptyDOMElement();
  });

  it('renders no raw literals', async () => {
    renderPseudo(shell(<EmptyNext wsId="w1" />).ui);
    await screen.findByTestId('empty-next');
    expectNoRawLiterals(document.body, { allow: [/https?:\/\/.*/] });
  });
});
