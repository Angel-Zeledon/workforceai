import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { SheetsKit } from '@/api/types';

const sheetsKit = vi.fn();
const sheetTemplate = vi.fn();
const createKey = vi.fn();
vi.mock('@/api/endpoints', () => ({
  deploymentsApi: {
    sheetsKit: (...a: unknown[]) => sheetsKit(...a),
    sheetTemplate: (...a: unknown[]) => sheetTemplate(...a),
  },
  apiKeysApi: { create: (...a: unknown[]) => createKey(...a) },
}));

import { SheetsTab } from './SheetsTab';

const KIT: SheetsKit = {
  deployment_id: 'd1',
  endpoint_slug: 'churn-model',
  endpoint_url: 'https://mlflow.test/api/v1/deployments/churn-model/predict',
  base_url: 'https://mlflow.test',
  auth_mode: 'api-key',
  needs_key: true,
  columns: ['age', 'plan'],
  apps_script: 'var MLFLOW_DEFAULTS = {"endpoint": "churn-model"};',
  excel_manifest_url: 'https://mlflow.test/api/v1/integrations/excel/manifest.xml',
  formulas: {
    sheets: '=PREDECIR("churn-model", A1:B100)',
    sheets_prob: '=PREDECIR_PROB("churn-model", A1:B100)',
    excel: '=MLFLOW.PREDECIR("churn-model", A1:B100)',
    excel_prob: '=MLFLOW.PREDECIR_PROB("churn-model", A1:B100)',
  },
  limits: { rows_per_call: 5000, rows_per_request: 500, seconds: 30 },
};

function renderTab() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <SheetsTab deploymentId="d1" slug="churn-model" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  sheetsKit.mockReset().mockResolvedValue(KIT);
  sheetTemplate.mockReset().mockResolvedValue(undefined);
  createKey.mockReset().mockResolvedValue({ token: 'pck_new_secret' });
});

describe('SheetsTab', () => {
  it('shows the model columns, the prefilled script and the formulas to copy', async () => {
    renderTab();
    const cols = await screen.findByTestId('sheets-columns');
    expect(within(cols).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['age', 'plan']);
    expect(screen.getByDisplayValue(KIT.apps_script)).toBeInTheDocument();
    expect(screen.getByDisplayValue('=PREDECIR("churn-model", A1:B100)')).toBeInTheDocument();
    expect(screen.getByDisplayValue('=MLFLOW.PREDECIR("churn-model", A1:B100)')).toBeInTheDocument();
    expect(screen.getByDisplayValue(KIT.excel_manifest_url)).toBeInTheDocument();
    expect(screen.getByText(/Up to 5000 rows per formula, sent in groups of 500/)).toBeInTheDocument();
  });

  it('downloads the sample sheet in both formats', async () => {
    const user = userEvent.setup();
    renderTab();
    await user.click(await screen.findByRole('button', { name: 'Download .xlsx' }));
    expect(sheetTemplate).toHaveBeenCalledWith('d1', 'xlsx', 'en', 'churn-model-template.xlsx');
    await user.click(screen.getByRole('button', { name: 'Download .csv' }));
    expect(sheetTemplate).toHaveBeenLastCalledWith('d1', 'csv', 'en', 'churn-model-template.csv');
  });

  it('creates a predict-only key and shows it once', async () => {
    const user = userEvent.setup();
    renderTab();
    await user.click(await screen.findByRole('button', { name: 'Create API key with predict scope' }));
    expect(createKey).toHaveBeenCalledWith({ name: 'sheets: churn-model', scopes: ['predict'] });
    expect(await screen.findByDisplayValue('pck_new_secret')).toBeInTheDocument();
    expect(screen.getByText('Shown only once: copy it now.')).toBeInTheDocument();
  });

  it('public deployments need no key; workspace mode says to switch', async () => {
    sheetsKit.mockResolvedValue({ ...KIT, auth_mode: 'public', needs_key: false });
    const { unmount } = renderTab();
    expect(await screen.findByText('This deployment is public: no key is needed.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Create API key/ })).toBeNull();
    unmount();
    sheetsKit.mockResolvedValue({ ...KIT, auth_mode: 'workspace' });
    renderTab();
    expect(await screen.findByText(/switch it to API key mode/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Create API key/ })).toBeNull();
  });

  it('without known columns the sample sheet is disabled', async () => {
    sheetsKit.mockResolvedValue({ ...KIT, columns: [] });
    renderTab();
    expect(await screen.findByText(/does not record its input columns/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Download .xlsx' })).toBeDisabled();
  });
});
