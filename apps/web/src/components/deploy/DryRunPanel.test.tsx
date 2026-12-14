import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DryRunPanel } from './DryRunPanel';
import { parsePayload, topClass } from './dryRun.helpers';

const endpoint = {
  deployment_id: 'd1',
  endpoint_slug: 'churn',
  columns: [
    { name: 'age', dtype: 'int64' },
    { name: 'plan', dtype: 'object' },
  ],
  target: 'churned',
  input_kind: 'rows',
  example_request: { rows: [{ age: 30, plan: 'pro' }] },
};
const dryRun = vi.fn();
vi.mock('@/api/endpoints', () => ({ deploymentsApi: { endpoint: async () => endpoint } }));
vi.mock('@/api/deployDryRun', () => ({ deployDryRunApi: { dryRun: (...a: unknown[]) => dryRun(...a) } }));

function setup(active = true) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DryRunPanel deploymentId="d1" endpointSlug="churn" active={active} />
    </QueryClientProvider>,
  );
}

describe('DryRunPanel', () => {
  beforeEach(() => dryRun.mockReset());

  it('shows the contract, seeds the example and scores it without recording', async () => {
    dryRun.mockResolvedValue({
      deployment_id: 'd1',
      endpoint_slug: 'churn',
      predictions: [{ index: 0, prediction: 'yes', probabilities: { yes: 0.9, no: 0.1 } }],
      latency_ms: 12.3,
      request_id: 'req-123',
      dry_run: true,
      ignored_columns: ['zip'],
    });
    setup();
    expect(await screen.findByText('age')).toBeTruthy();
    expect(screen.getByText('int64')).toBeTruthy();
    const box = (await screen.findByRole('textbox', { name: 'Payload' })) as HTMLTextAreaElement;
    await waitFor(() => expect(box.value).toContain('"age": 30'));
    await userEvent.click(screen.getByRole('button', { name: /run dry run/i }));
    expect(await screen.findByTestId('dry-run-result')).toBeTruthy();
    expect(dryRun).toHaveBeenCalledWith('churn', { rows: [{ age: 30, plan: 'pro' }] });
    expect(screen.getByText('Dry run: nothing recorded')).toBeTruthy();
    expect(screen.getByText(/yes · 90%/)).toBeTruthy();
    expect(screen.getByText(/Ignored columns .*zip/)).toBeTruthy();
    expect(screen.getByText('req-123')).toBeTruthy();
  });

  it('refuses invalid JSON before calling the server', async () => {
    setup();
    const box = await screen.findByRole('textbox', { name: 'Payload' });
    await userEvent.clear(box);
    await userEvent.type(box, 'not json');
    await userEvent.click(screen.getByRole('button', { name: /run dry run/i }));
    expect(await screen.findByText(/not valid JSON/i)).toBeTruthy();
    expect(dryRun).not.toHaveBeenCalled();
  });

  it('names a failed signature check instead of a generic error', async () => {
    const err = Object.assign(new Error('Request failed with status code 409'), {
      isAxiosError: true,
      response: { status: 409, data: { code: 'artifact_integrity_failed', detail: 'x', params: {} } },
    });
    dryRun.mockRejectedValue(err);
    const trace: string[] = [];
    const onErr = (ev: ErrorEvent) => trace.push(`window error: ${String(ev.error)}`);
    window.addEventListener('error', onErr);
    const onRej = (e: unknown) => trace.push(`unhandledRejection: ${String(e)}`);
    process.on('unhandledRejection', onRej);
    setup();
    try {
      await screen.findByRole('textbox', { name: 'Payload' });
      trace.push('textbox found');
      await userEvent.click(screen.getByRole('button', { name: /run dry run/i }));
      trace.push('clicked');
      expect(await screen.findByText(/failed its signature check/i)).toBeTruthy();
    } catch (e) {
      trace.push(`caught: ${String(e)}`);
      throw new Error(trace.join(' | '));
    } finally {
      window.removeEventListener('error', onErr);
      process.off('unhandledRejection', onRej);
    }
  });

  it('cannot run on a deployment that is not active', async () => {
    setup(false);
    await screen.findByRole('textbox', { name: 'Payload' });
    expect((screen.getByRole('button', { name: /run dry run/i }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('dry run helpers', () => {
  it('reads the shapes people paste', () => {
    expect(parsePayload('{"rows":[{"a":1}]}')).toMatchObject({ ok: true, nRows: 1 });
    expect(parsePayload('[{"a":1},{"a":2}]')).toMatchObject({ ok: true, body: { rows: [{ a: 1 }, { a: 2 }] }, nRows: 2 });
    expect(parsePayload('{"a":1}')).toMatchObject({ ok: true, body: { rows: [{ a: 1 }] } });
    expect(parsePayload('{"columns":["a"],"values":[[1],[2]]}')).toMatchObject({ ok: true, nRows: 2 });
    expect(parsePayload('{"rows":[]}')).toEqual({ ok: false, problem: 'empty' });
    expect(parsePayload('{"rows":[1]}')).toEqual({ ok: false, problem: 'badValues' });
    expect(parsePayload('nope')).toEqual({ ok: false, problem: 'json' });
    expect(parsePayload('3')).toEqual({ ok: false, problem: 'notObject' });
  });
  it('finds the most likely class', () => {
    expect(topClass({ a: 0.2, b: 0.8 })).toEqual({ label: 'b', p: 0.8 });
    expect(topClass(undefined)).toBeNull();
  });
});
