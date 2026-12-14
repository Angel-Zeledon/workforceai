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

import { OnboardingCard, packItemPath } from '@/components/onboarding/OnboardingCard';

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ user: { id: 'u1', email: 'a@b.co' } as never });
  guideApi.members.mockResolvedValue([{ user_id: 'u1', role: 'member' }]);
  guideApi.get.mockResolvedValue(progress());
});

const card = () => <OnboardingCard wsId="w1" persona="de" />;

describe('OnboardingCard', () => {
  it('lists the role steps, ticks the ones the workspace already has and says what is next', async () => {
    render(shell(card()).ui);
    const region = await screen.findByRole('region', { name: 'Get started as Data engineer' });
    expect(within(region).getByText('1 of 6 done')).toBeInTheDocument();
    expect(within(region).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '1');
    expect(within(region).getByTestId('persona-step-source')).toHaveAttribute('data-done', 'true');
    expect(within(region).getByTestId('persona-step-check')).toHaveAttribute('data-done', 'false');
    expect(within(region).getByRole('link', { name: /Add data checks/ })).toHaveAttribute('href', '/workspaces/w1/datasets');
    expect(within(region).getByRole('link', { name: 'Create a workflow' })).toHaveAttribute('href', '/workspaces/w1/orchestration');
    // a done step has no hint and no "learn how"; an open one links into the lesson on the learning site
    expect(within(region).queryByText(/Add a file, a database table/)).toBeNull();
    const learn = within(region).getAllByRole('link', { name: /Learn how/ });
    expect(learn).toHaveLength(5);
    expect(learn[0]!.getAttribute('href')).toMatch(/\/courses\/data-engineer\/quality\/checks-and-quarantine$/);
    expect(within(region).getByRole('link', { name: 'Open the Data engineer track' })).toHaveAttribute(
      'href',
      expect.stringMatching(/\/courses\/data-engineer$/),
    );
    expect(guideApi.get).toHaveBeenCalledWith('w1', 'de');
  });

  it('"Not for me" skips a step and "Add back" undoes it', async () => {
    guideApi.patch.mockResolvedValue(
      progress({
        steps: progress().steps.map((s) => (s.key === 'features' ? { ...s, skipped: true } : s)),
        next_step: 'check',
      }),
    );
    render(shell(card()).ui);
    const region = await screen.findByRole('region', { name: 'Get started as Data engineer' });
    fireEvent.click(within(region).getByRole('button', { name: /Not for me\s+Publish features/ }));
    await waitFor(() => expect(guideApi.patch).toHaveBeenCalledWith('w1', 'de', { skip: ['features'] }));
    const back = await within(region).findByRole('button', { name: /Add back\s+Publish features/ });
    expect(within(region).getByTestId('persona-step-features')).toHaveAttribute('data-skipped', 'true');
    guideApi.patch.mockResolvedValue(progress());
    fireEvent.click(back);
    await waitFor(() => expect(guideApi.patch).toHaveBeenLastCalledWith('w1', 'de', { unskip: ['features'] }));
  });

  it('loads the sample pack and links to what it made, failures included', async () => {
    guideApi.samplePack.mockResolvedValue({
      persona: 'de',
      items: [],
      progress: progress({
        sample_pack: {
          at: '2026-12-14T00:00:00Z',
          items: [
            { key: 'source', kind: 'data_source', name: 'titanic', status: 'created', id: 'ds1' },
            { key: 'check', kind: 'suite', name: 'Titanic basics', status: 'failed', id: null, code: 'validation_suite_limit' },
          ],
        },
      }),
    });
    render(shell(card()).ui);
    const region = await screen.findByRole('region', { name: 'Get started as Data engineer' });
    fireEvent.click(within(region).getByRole('button', { name: 'Load the sample' }));
    await waitFor(() => expect(guideApi.samplePack).toHaveBeenCalledWith('w1', 'de', 'en'));
    const list = await within(region).findByRole('list', { name: 'Sample ready' });
    expect(within(list).getByRole('link', { name: 'Open' })).toHaveAttribute('href', '/workspaces/w1/datasets/ds1');
    expect(within(list).getByText(/Not created/)).toBeInTheDocument();
    expect(within(region).getByRole('button', { name: 'Load it again' })).toBeInTheDocument();
  });

  it('can be hidden and brought back', async () => {
    guideApi.patch.mockResolvedValueOnce(progress({ dismissed: true }));
    render(shell(card()).ui);
    fireEvent.click(await screen.findByRole('button', { name: 'Hide this card' }));
    await waitFor(() => expect(guideApi.patch).toHaveBeenCalledWith('w1', 'de', { dismissed: true }));
    expect(await screen.findByRole('button', { name: 'Show the guided start' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: /Get started/ })).toBeNull();
  });

  it('a finished start shows the track instead of the steps', async () => {
    guideApi.get.mockResolvedValue(progress({ complete: true, done: 6, next_step: null }));
    render(shell(card()).ui);
    expect(await screen.findByText('You have covered the first steps of this role.')).toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'Guided start steps' })).toBeNull();
  });

  it('read-only members do not see it and the server is not asked', async () => {
    guideApi.members.mockResolvedValue([{ user_id: 'u1', role: 'viewer' }]);
    render(shell(card()).ui);
    await waitFor(() => expect(guideApi.members).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole('region')).toBeNull();
  });

  it('shows nothing when the progress cannot be loaded', async () => {
    guideApi.get.mockRejectedValue(new Error('boom'));
    render(shell(card()).ui);
    await waitFor(() => expect(guideApi.get).toHaveBeenCalled());
    expect(screen.queryByRole('region')).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('renders no raw literals', async () => {
    renderPseudo(shell(card()).ui);
    await screen.findByRole('list', { name: /Guided start steps/ });
    expectNoRawLiterals(document.body, { allow: [/https?:\/\/.*/] });
  });
});

describe('packItemPath', () => {
  it('opens each kind of item where it lives, and nothing for a failed one', () => {
    const w = '/workspaces/w1';
    expect(packItemPath(w, { key: 'p', kind: 'project', name: 'x', status: 'created', id: 'p1' })).toBe(`${w}/projects/p1`);
    expect(packItemPath(w, { key: 'l', kind: 'pipeline', name: 'x', status: 'existing', id: 's1', extra: { project_id: 'p1' } })).toBe(
      `${w}/projects/p1/pipeline-studio/s1`,
    );
    expect(packItemPath(w, { key: 'v', kind: 'pivot', name: 'x', status: 'created', id: 'v1', extra: { data_source_id: 'd1' } })).toBe(`${w}/datasets/d1`);
    expect(packItemPath(w, { key: 'p', kind: 'prompt', name: 'x', status: 'created', id: 'q1' })).toBe(`${w}/prompts`);
    expect(packItemPath(w, { key: 'p', kind: 'project', name: 'x', status: 'failed', id: null })).toBeNull();
  });
});
