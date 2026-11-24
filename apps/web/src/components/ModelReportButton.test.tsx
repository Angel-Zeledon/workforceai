import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

vi.mock('@/api/downloads', async (original) => ({
  ...(await original<typeof import('@/api/downloads')>()),
  fetchFile: vi.fn(),
  saveBlob: vi.fn(),
}));

import { fetchFile, saveBlob } from '@/api/downloads';
import { ModelReportButton } from '@/components/ModelReportButton';
import type { DownloadableModel } from '@/hooks/useModelDownload';
import { useDownloads } from '@/state/downloads';

const model: DownloadableModel = {
  runId: 'run12345-x',
  trialId: 't1',
  modelId: 'lr',
  name: 'Logistic regression',
  status: 'succeeded',
  hasArtifact: true,
};

describe('ModelReportButton', () => {
  beforeEach(() => {
    useDownloads.setState({ items: [] });
    vi.mocked(fetchFile).mockReset();
    vi.mocked(saveBlob).mockReset();
  });

  it('downloads the PDF in the interface language by default', async () => {
    vi.mocked(fetchFile).mockResolvedValue({ blob: new Blob(['%PDF']) });
    render(<ModelReportButton model={model} />);
    await userEvent.click(screen.getByRole('button', { name: /Download the plain-language report/ }));
    await waitFor(() => expect(saveBlob).toHaveBeenCalled());
    expect(vi.mocked(fetchFile).mock.calls[0]![0]).toBe('/runs/run12345-x/trials/t1/report.pdf?lang=en');
    expect(vi.mocked(saveBlob).mock.calls[0]![1]).toBe('lr_run-run12345_report_en.pdf');
  });

  it('lets the person pick Spanish', async () => {
    vi.mocked(fetchFile).mockResolvedValue({ blob: new Blob(['%PDF']) });
    render(<ModelReportButton model={model} />);
    await userEvent.selectOptions(screen.getByLabelText('Report language'), 'es');
    await userEvent.click(screen.getByRole('button', { name: /Download the plain-language report/ }));
    await waitFor(() => expect(fetchFile).toHaveBeenCalled());
    expect(vi.mocked(fetchFile).mock.calls[0]![0]).toContain('lang=es');
  });

  it('shows the error when the server refuses', async () => {
    vi.mocked(fetchFile).mockRejectedValue(
      Object.assign(new Error('x'), { response: { status: 409, data: { detail: 'not finished' } } }),
    );
    render(<ModelReportButton model={model} />);
    await userEvent.click(screen.getByRole('button', { name: /Download the plain-language report/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not create the report');
  });

  it('is disabled while the model is still training', () => {
    render(<ModelReportButton model={{ ...model, status: 'running', hasArtifact: false }} />);
    expect(screen.getByRole('button', { name: /Download the plain-language report/ })).toBeDisabled();
  });
});
