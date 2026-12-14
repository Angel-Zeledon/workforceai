import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { EdgeExportCard } from './EdgeExportCard';

const m = vi.hoisted(() => ({ preview: vi.fn(), download: vi.fn() }));

vi.mock('@/api/endpoints', () => ({
  runsApi: { edgeExportPreview: m.preview, edgeExport: m.download },
}));

beforeEach(() => {
  m.preview.mockReset();
  m.download.mockReset();
});

const mount = () => render(<EdgeExportCard runId="r1" trialId="t1" modelId="rf" />);

describe('EdgeExportCard', () => {
  it('previews size and agreement, then downloads with the chosen options', async () => {
    m.preview.mockResolvedValue({
      size_before: 4_000_000,
      size_after: 1_000_000,
      ratio: 0.25,
      effect: null,
      parity: { agreement: 0.99, passed: true },
    });
    m.download.mockResolvedValue(undefined);
    const user = userEvent.setup();
    mount();
    await user.selectOptions(screen.getByLabelText('Quantization'), 'dynamic_uint8');
    await user.click(screen.getByLabelText('ORT format'));
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByText(/agrees with the original on/)).toBeInTheDocument();
    expect(m.preview).toHaveBeenCalledWith('r1', 't1', 'dynamic_uint8');
    await user.click(screen.getByRole('button', { name: 'Download edge bundle' }));
    await waitFor(() =>
      expect(m.download).toHaveBeenCalledWith(
        'r1',
        't1',
        { quantization: 'dynamic_uint8', ort_format: true, accept_mismatch: false },
        expect.stringMatching(/_edge\.zip$/),
      ),
    );
  });

  it('asks for an explicit OK when the quantized model disagrees', async () => {
    m.preview.mockResolvedValue({
      size_before: 4_000_000,
      size_after: 1_000_000,
      ratio: 0.25,
      parity: { agreement: 0.6, passed: false },
    });
    m.download.mockResolvedValue(undefined);
    const user = userEvent.setup();
    mount();
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    const accept = await screen.findByLabelText(/disagrees with the original/);
    const download = screen.getByRole('button', { name: 'Download edge bundle' });
    expect(download).toBeDisabled();
    await user.click(accept);
    expect(download).toBeEnabled();
    await user.click(download);
    await waitFor(() =>
      expect(m.download).toHaveBeenCalledWith(
        'r1',
        't1',
        { quantization: 'dynamic_int8', ort_format: false, accept_mismatch: true },
        expect.any(String),
      ),
    );
  });
});
