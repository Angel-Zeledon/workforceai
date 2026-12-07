import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ComplianceState, RiskQuestionnaire } from '@/api/types';
import { CompliancePanel } from './CompliancePanel';

const getMock = vi.fn();
const saveTextMock = vi.fn();
const saveRiskMock = vi.fn();
const saveRkMock = vi.fn();
const questionnaireMock = vi.fn();
const cardMock = vi.fn();
const fetchFileMock = vi.fn();
const saveBlobMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  complianceApi: {
    get: (...a: unknown[]) => getMock(...a),
    saveText: (...a: unknown[]) => saveTextMock(...a),
    saveRisk: (...a: unknown[]) => saveRiskMock(...a),
    saveRecordKeeping: (...a: unknown[]) => saveRkMock(...a),
    questionnaire: (...a: unknown[]) => questionnaireMock(...a),
    card: (...a: unknown[]) => cardMock(...a),
  },
  compliancePaths: {
    cardPdf: (id: string, lang: string) => `/deployments/${id}/model-card.pdf?lang=${lang}`,
    records: (id: string, f: string) => `/deployments/${id}/records/export?format=${f}`,
  },
}));
vi.mock('@/api/downloads', () => ({
  fetchFile: (...a: unknown[]) => fetchFileMock(...a),
  saveBlob: (...a: unknown[]) => saveBlobMock(...a),
}));

const state = (over: Partial<ComplianceState> = {}): ComplianceState => ({
  deployment_id: 'd-1',
  disclaimer: 'not legal advice',
  text: { intended_use: 'Rank leads', out_of_scope: null, limitations: null, human_oversight: null, contact: null },
  risk: null,
  risk_answers: {},
  has_decision_rule: false,
  record_keeping: {
    log_inputs: true,
    log_outputs: true,
    retention_days: null,
    masked_columns: [],
    max_retention_days: 365,
    export_max_rows: 100000,
  },
  can_edit: true,
  can_admin: true,
  ...over,
});

const questionnaire: RiskQuestionnaire = {
  version: 'v1',
  answers: ['yes', 'no', 'unsure'],
  disclaimer: 'x',
  scope_note: 'x',
  links: [],
  stages: [
    { id: 'prohibited', title: 'Step 1', questions: [{ id: 'p_a', text: 'Is it banned?' }] },
    { id: 'high', title: 'Step 2', questions: [{ id: 'h_employment', text: 'Does it hire people?' }] },
  ],
};

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <CompliancePanel deploymentId="d-1" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getMock.mockResolvedValue(state());
  questionnaireMock.mockResolvedValue(questionnaire);
  saveTextMock.mockResolvedValue(state());
  saveRkMock.mockResolvedValue(state());
  fetchFileMock.mockResolvedValue({ blob: new Blob(['x']) });
});

describe('CompliancePanel', () => {
  it('says it is documentation support, not legal advice', async () => {
    mount();
    expect(await screen.findByText(/not legal advice/i)).toBeInTheDocument();
  });

  it('saves the written model card fields', async () => {
    mount();
    const box = await screen.findByLabelText('Known limitations');
    await userEvent.type(box, 'Weak on new markets');
    await userEvent.click(screen.getAllByRole('button', { name: 'Save' })[0]);
    await waitFor(() => expect(saveTextMock).toHaveBeenCalled());
    expect(saveTextMock.mock.calls[0][1]).toMatchObject({
      intended_use: 'Rank leads',
      limitations: 'Weak on new markets',
    });
  });

  it('downloads the PDF in both languages and the JSON', async () => {
    cardMock.mockResolvedValue({ schema_version: 1 });
    mount();
    await userEvent.click(await screen.findByRole('button', { name: /PDF \(English\)/ }));
    await waitFor(() => expect(saveBlobMock).toHaveBeenCalled());
    expect(fetchFileMock.mock.calls[0][0]).toBe('/deployments/d-1/model-card.pdf?lang=en');
    await userEvent.click(screen.getByRole('button', { name: /PDF \(Spanish\)/ }));
    await waitFor(() => expect(fetchFileMock).toHaveBeenCalledTimes(2));
    expect(fetchFileMock.mock.calls[1][0]).toContain('lang=es');
    await userEvent.click(screen.getByRole('button', { name: 'JSON' }));
    await waitFor(() => expect(saveBlobMock).toHaveBeenCalledTimes(3));
  });

  it('walks the questionnaire and saves the answers', async () => {
    saveRiskMock.mockResolvedValue({});
    mount();
    await userEvent.click(await screen.findByRole('button', { name: 'Start' }));
    expect(await screen.findByText('Is it banned?')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    const radios = await screen.findAllByRole('radio', { name: 'Yes' });
    await userEvent.click(radios[0]);
    await userEvent.click(screen.getByRole('button', { name: 'See the result' }));
    await waitFor(() => expect(saveRiskMock).toHaveBeenCalled());
    expect(saveRiskMock.mock.calls[0][1]).toEqual({ h_employment: 'yes' });
  });

  it('shows the stored category, obligations and official links', async () => {
    getMock.mockResolvedValue(
      state({
        risk: {
          category: 'high',
          name: 'High risk',
          obligations: ['Keep logs'],
          notes: ['Ask a lawyer'],
          disclaimer: 'x',
          links: [{ id: 'ai_act', url: 'https://eur-lex.europa.eu/eli/reg/2024/1689/oj' }],
          assessed_at: '2026-12-01T10:00:00Z',
        },
      }),
    );
    mount();
    expect(await screen.findByText('High risk')).toBeInTheDocument();
    expect(screen.getByText('Keep logs')).toBeInTheDocument();
    const link = screen.getByRole('link', { name: /AI Act, full text/ });
    expect(link).toHaveAttribute('href', 'https://eur-lex.europa.eu/eli/reg/2024/1689/oj');
  });

  it('lets an admin save record keeping and export', async () => {
    mount();
    const masked = await screen.findByRole('textbox', { name: /Mask these columns/ });
    await userEvent.type(masked, 'email, phone');
    await userEvent.click(screen.getByRole('switch', { name: 'Keep the answers' }));
    const save = screen.getAllByRole('button', { name: 'Save' }).at(-1)!;
    await userEvent.click(save);
    await waitFor(() => expect(saveRkMock).toHaveBeenCalled());
    expect(saveRkMock.mock.calls[0][1]).toEqual({
      log_inputs: true,
      log_outputs: false,
      retention_days: null,
      masked_columns: ['email', 'phone'],
    });
    await userEvent.click(screen.getByRole('button', { name: 'Download' }));
    await waitFor(() => expect(fetchFileMock).toHaveBeenCalled());
    expect(fetchFileMock.mock.calls[0][0]).toContain('/records/export?format=csv');
  });

  it('is read-only for people who cannot edit or administer', async () => {
    getMock.mockResolvedValue(state({ can_edit: false, can_admin: false }));
    mount();
    expect(await screen.findByLabelText('Known limitations')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Start' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Download' })).not.toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Keep the input rows' })).toBeDisabled();
  });
});
