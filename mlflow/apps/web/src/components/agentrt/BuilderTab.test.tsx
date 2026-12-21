import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { agent, apiError, catalog, version } from './shipFixtures';

const api = vi.hoisted(() => ({ patch: vi.fn(), createVersion: vi.fn() }));
vi.mock('@/api/agentrt', async (orig) => ({ ...(await orig<typeof import('@/api/agentrt')>()), agentApi: api }));
vi.mock('@/api/genai', () => ({ genaiApi: { prompts: vi.fn(), prompt: vi.fn(), version: vi.fn() } }));

import { BuilderTab } from './BuilderTab';

function setup(canWrite = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <BuilderTab wsId="w1" agent={agent} catalog={catalog} canWrite={canWrite} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.createVersion.mockResolvedValue(version(3));
});

describe('BuilderTab', () => {
  it('groups tools by family, hides the agent itself and never lets a destructive tool run unasked', async () => {
    const user = userEvent.setup();
    setup();
    expect(screen.getByLabelText('list_runs')).toBeChecked();
    expect(screen.getByText('Deployed models')).toBeInTheDocument();
    expect(screen.getByLabelText('helper')).not.toBeChecked();
    expect(screen.queryByLabelText('reviewer')).not.toBeInTheDocument();

    await user.click(screen.getByLabelText('churn'));
    expect(screen.getByLabelText('churn')).toBeChecked();
    expect(screen.getByLabelText('Approval rule for deployment:churn')).toBeInTheDocument();

    await user.click(screen.getByLabelText('rollback_deployment'));
    const rule = screen.getByLabelText('Approval rule for rollback_deployment');
    expect(within(rule).getByRole('option', { name: 'Run without asking' })).toBeDisabled();
    expect(within(rule).getByRole('option', { name: 'Wait for approval' })).not.toBeDisabled();
  });

  it('keeps the numbers as typed: a decimal comma, and a limit cleared and typed again', async () => {
    const user = userEvent.setup();
    setup();
    const box = (id: string) => document.getElementById(id) as HTMLInputElement;
    await user.type(box('spec-budget'), '0,5');
    await user.clear(box('spec-max_steps'));
    await user.type(box('spec-max_steps'), '5');
    await user.click(screen.getByRole('button', { name: 'JSON' }));
    const spec = JSON.parse((screen.getByLabelText('Agent definition (JSON)') as HTMLTextAreaElement).value);
    expect(spec.budget).toEqual({ max_cost_usd: 0.5 });
    expect(spec.limits.max_steps).toBe(5);
  });

  it('round-trips between the form and the JSON editor', async () => {
    const user = userEvent.setup();
    setup();
    await user.click(screen.getByLabelText('churn'));
    await user.click(screen.getByRole('button', { name: 'JSON' }));
    const editor = screen.getByLabelText('Agent definition (JSON)') as HTMLTextAreaElement;
    const parsed = JSON.parse(editor.value) as { instructions: string; tools: string[] };
    expect(parsed.instructions).toBe('Review the runs');
    expect(parsed.tools).toEqual(['deployment:churn', 'list_runs']);

    fireEvent.change(editor, {
      target: { value: JSON.stringify({ instructions: 'New text', tools: ['comment_on_run'], approval: { write: 'auto' } }) },
    });
    await user.click(screen.getByRole('button', { name: 'Form' }));
    expect(screen.getByLabelText('Instructions')).toHaveValue('New text');
    expect(screen.getByLabelText('comment_on_run')).toBeChecked();
    expect(screen.getByLabelText('list_runs')).not.toBeChecked();
    expect(screen.getByLabelText('Tools that change something')).toHaveValue('auto');
  });

  it('keeps the JSON editor open when the JSON is not valid', async () => {
    const user = userEvent.setup();
    setup();
    await user.click(screen.getByRole('button', { name: 'JSON' }));
    fireEvent.change(screen.getByLabelText('Agent definition (JSON)'), { target: { value: '{not json' } });
    await user.click(screen.getByRole('button', { name: 'Form' }));
    expect(screen.getByRole('alert')).toHaveTextContent(/not valid JSON/);
    expect(screen.getByLabelText('Agent definition (JSON)')).toBeInTheDocument();
  });

  it('saves a new version with a note and shows a coded spec error', async () => {
    const user = userEvent.setup();
    setup();
    await user.type(screen.getByLabelText('Version note'), 'tighter limits');
    await user.click(screen.getByRole('button', { name: 'Save as new version' }));
    await waitFor(() =>
      expect(api.createVersion).toHaveBeenCalledWith('w1', 'a1', {
        spec: expect.objectContaining({ instructions: 'Review the runs', tools: ['list_runs'] }),
        note: 'tighter limits',
      }),
    );
    expect(await screen.findByText('Saved as version 3')).toBeInTheDocument();

    api.createVersion.mockRejectedValue(apiError(422, 'agent_spec_invalid', { field: 'tools.x', problem: 'unknown tool' }));
    await user.click(screen.getByRole('button', { name: 'Save as new version' }));
    expect(await screen.findByText('The agent definition is not valid (tools.x: unknown tool).')).toBeInTheDocument();
  });

  it('is read-only for viewers', () => {
    setup(false);
    expect(screen.getByLabelText('Instructions')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Save as new version' })).not.toBeInTheDocument();
  });
});
