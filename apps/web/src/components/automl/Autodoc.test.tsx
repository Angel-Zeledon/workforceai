import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { autodocApi } from '@/api/automl';
import * as downloads from '@/api/downloads';
import { AutodocButtons } from './AutodocButtons';
import { AutodocTemplateCard } from './AutodocTemplateCard';

vi.mock('@/api/automl', () => ({
  autodocApi: {
    template: vi.fn(),
    saveTemplate: vi.fn(),
    path: (r: string, t: string, f: string, l: string) => `/runs/${r}/trials/${t}/autodoc?format=${f}&lang=${l}`,
  },
}));
vi.mock('@/api/downloads', () => ({ fetchFile: vi.fn(), saveBlob: vi.fn() }));

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe('AutodocButtons', () => {
  beforeEach(() => vi.clearAllMocks());

  it('downloads the PDF and the training notebook', async () => {
    vi.mocked(downloads.fetchFile).mockResolvedValue({ blob: new Blob(['x']) });
    wrap(<AutodocButtons runId="run12345" trialId="t1" modelId="rf" />);
    await userEvent.click(screen.getByRole('button', { name: /documentation \(pdf\)/i }));
    await waitFor(() => expect(downloads.saveBlob).toHaveBeenCalledTimes(1));
    expect(vi.mocked(downloads.fetchFile).mock.calls[0][0]).toContain('format=pdf');
    expect(vi.mocked(downloads.saveBlob).mock.calls[0][1]).toMatch(/^rf_run-run12345_autodoc_\w+\.pdf$/);
    await userEvent.click(screen.getByRole('button', { name: /training notebook/i }));
    await waitFor(() => expect(downloads.saveBlob).toHaveBeenCalledTimes(2));
    expect(vi.mocked(downloads.fetchFile).mock.calls[1][0]).toContain('/export/training_notebook');
  });

  it('shows the error when the document cannot be made', async () => {
    vi.mocked(downloads.fetchFile).mockRejectedValue(new Error('boom'));
    wrap(<AutodocButtons runId="r" trialId="t" modelId="rf" />);
    await userEvent.click(screen.getByRole('button', { name: /documentation \(html\)/i }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});

describe('AutodocTemplateCard', () => {
  beforeEach(() => vi.clearAllMocks());
  const tpl = {
    title: '',
    header_text: 'ACME',
    footer_text: '',
    sections: ['overview', 'data'] as const,
    has_logo: false,
    available_sections: ['overview', 'data', 'features'] as const,
  };

  it('saves the chosen sections and texts', async () => {
    vi.mocked(autodocApi.template).mockResolvedValue({ ...tpl, sections: [...tpl.sections], available_sections: [...tpl.available_sections] });
    vi.mocked(autodocApi.saveTemplate).mockResolvedValue({ ...tpl, sections: ['overview', 'features'], available_sections: [...tpl.available_sections] });
    wrap(<AutodocTemplateCard wsId="w1" />);
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Features' }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Data' }));
    await userEvent.click(screen.getByRole('button', { name: /save template/i }));
    await waitFor(() => expect(autodocApi.saveTemplate).toHaveBeenCalled());
    const body = vi.mocked(autodocApi.saveTemplate).mock.calls[0][1];
    expect(body.sections).toEqual(['overview', 'features']);
    expect(body.header_text).toBe('ACME');
    expect('logo_png_b64' in body).toBe(false);
  });

  it('cannot save without a section', async () => {
    vi.mocked(autodocApi.template).mockResolvedValue({ ...tpl, sections: ['overview'], available_sections: [...tpl.available_sections] });
    wrap(<AutodocTemplateCard wsId="w1" />);
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Overview' }));
    expect(screen.getByRole('button', { name: /save template/i })).toBeDisabled();
  });
});
