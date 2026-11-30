import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CopyField } from './CopyField';
import { DeployExportPanel } from './DeployExportPanel';
import { buildMonitorSnippet, pickDefaultTrial, selectCandidates } from './deployExport.helpers';
import { trialKitPath } from '@/api/endpoints';
import { resetOnnxSupportCache } from '@/hooks/useOnnxSupport';

const m = vi.hoisted(() => ({
  trialExport: vi.fn(),
  trialKit: vi.fn(),
  onnxSupport: vi.fn(),
  trialPromote: vi.fn(),
  trialGet: vi.fn(),
  extList: vi.fn(),
  extCreate: vi.fn(),
  extRotate: vi.fn(),
  extRemove: vi.fn(),
}));

vi.mock('@/api/endpoints', async (orig) => {
  const actual = await orig<typeof import('@/api/endpoints')>();
  return {
    ...actual,
    runsApi: {
      ...actual.runsApi,
      trialExport: m.trialExport,
      trialKit: m.trialKit,
      trialOnnxSupport: m.onnxSupport,
      trialPromote: m.trialPromote,
    },
    trialsApi: { ...actual.trialsApi, get: m.trialGet },
    externalDeploymentsApi: {
      list: m.extList,
      create: m.extCreate,
      rotateKey: m.extRotate,
      remove: m.extRemove,
    },
  };
});

const trials = [
  { id: 'base', model_id: 'dummy', name: 'Baseline', status: 'succeeded', has_artifact: true, is_baseline: true },
  { id: 't1', model_id: 'rf', name: 'Random Forest', status: 'succeeded', has_artifact: true },
  { id: 't2', model_id: 'lr', name: 'Logistic', status: 'succeeded', has_artifact: true },
  { id: 'bad', model_id: 'xx', name: 'Failed', status: 'failed', has_artifact: false },
];

const MONITOR_URL = 'https://studio.test/api/v1/external-deployments/e1/predictions';
const ext = {
  id: 'e1',
  workspace_id: 'ws1',
  deployment_id: 'd1',
  trial_id: 't1',
  name: 'prod-ecs',
  platform: 'aws-ecs',
  url: null,
  key_prefix: 'pcm_ab12',
  key_active: true,
  key_rotated_at: null,
  last_ingest_at: null,
  record_count: 3,
  created_at: null,
  monitor_url: MONITOR_URL,
};

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <DeployExportPanel runId="r1" workspaceId="ws1" trials={trials} defaultTrialId="t1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.trialExport.mockResolvedValue(undefined);
  m.trialKit.mockResolvedValue(undefined);
  resetOnnxSupportCache();
  m.onnxSupport.mockResolvedValue({ supported: true, code: null, params: {} });
  m.trialGet.mockResolvedValue({ id: 't1', fitted_pipeline_id: null });
  m.extList.mockResolvedValue([]);
});

describe('helpers', () => {
  it('excludes baseline and failed trials from candidates and default', () => {
    expect(selectCandidates(trials).map((t) => t.id)).toEqual(['t1', 't2']);
    expect(pickDefaultTrial(trials, 'base')?.id).toBe('t1');
    expect(pickDefaultTrial(trials, 't2')?.id).toBe('t2');
  });

  it('builds kit path and monitor snippet', () => {
    expect(trialKitPath('r1', 't1', 'aws-ecs')).toBe('/runs/r1/trials/t1/export/kit?target=aws-ecs');
    expect(buildMonitorSnippet(MONITOR_URL)).toContain(MONITOR_URL);
  });
});

describe('Download tab', () => {
  it('hits the export route per format for the default (non-baseline) trial', async () => {
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Download joblib' }));
    await waitFor(() => expect(m.trialExport).toHaveBeenCalledWith('r1', 't1', 'joblib', 'rf.joblib'));
    fireEvent.click(screen.getByRole('button', { name: 'Download pickle' }));
    await waitFor(() => expect(m.trialExport).toHaveBeenCalledWith('r1', 't1', 'pickle', 'rf.pkl'));
    fireEvent.click(screen.getByRole('button', { name: 'Download Full bundle (zip)' }));
    await waitFor(() =>
      expect(m.trialExport).toHaveBeenCalledWith('r1', 't1', 'bundle', 'rf_bundle.zip'),
    );
    expect(screen.getByText(/only load files you trust/i)).toBeTruthy();
    // Baseline is not offered in the model picker.
    const picker = screen.getByLabelText('Model to export') as HTMLSelectElement;
    expect(Array.from(picker.options).map((o) => o.value)).toEqual(['t1', 't2']);
  });

  it('downloads ONNX when the server allows it', async () => {
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Download ONNX' }));
    await waitFor(() => expect(m.trialExport).toHaveBeenCalledWith('r1', 't1', 'onnx', 'rf.onnx'));
    expect(
      (screen.getByRole('button', { name: 'Download ONNX' }) as HTMLButtonElement).disabled,
    ).toBe(false);
  });

  it('disables ONNX up front, with the reason, when the server says it cannot be made', async () => {
    m.onnxSupport.mockResolvedValue({
      supported: false,
      code: 'onnx_model_unsupported',
      params: { model: 'XGBClassifier', detail: 'needs a converter' },
    });
    renderPanel();
    await waitFor(() =>
      expect(screen.getByText(/ONNX cannot represent the model 'XGBClassifier'/)).toBeTruthy(),
    );
    expect(
      (screen.getByRole('button', { name: 'Download ONNX' }) as HTMLButtonElement).disabled,
    ).toBe(true);
    expect(
      (screen.getByRole('button', { name: 'Download joblib' }) as HTMLButtonElement).disabled,
    ).toBe(false);
    expect(m.trialExport).not.toHaveBeenCalled();
  });

  it('disables ONNX with the server reason after a 422', async () => {
    m.trialExport.mockRejectedValueOnce({
      response: { status: 422, data: { detail: 'ONNX is not available for this model family' } },
      isAxiosError: true,
      message: 'x',
    });
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Download ONNX' }));
    await waitFor(() =>
      expect(
        (screen.getByRole('button', { name: 'Download ONNX' }) as HTMLButtonElement).disabled,
      ).toBe(true),
    );
    expect(screen.getByText(/ONNX is not available for this model family/)).toBeTruthy();
  });
});

describe('Deploy anywhere tab', () => {
  it('has a kit button per target and expandable steps', async () => {
    renderPanel();
    fireEvent.click(screen.getByRole('tab', { name: 'Deploy anywhere' }));
    const targets: Array<[string, string]> = [
      ['Docker', 'docker'],
      ['AWS ECS', 'aws-ecs'],
      ['AWS SageMaker', 'aws-sagemaker'],
      ['Azure Container Apps', 'azure-containerapps'],
      ['Google Cloud Run', 'gcp-cloudrun'],
      ['Kubernetes', 'kubernetes'],
    ];
    for (const [label, target] of targets) {
      fireEvent.click(screen.getByRole('button', { name: `Download kit for ${label}` }));
      await waitFor(() =>
        expect(m.trialKit).toHaveBeenCalledWith('r1', 't1', target, `rf_${target}_kit.zip`),
      );
    }
    expect(screen.getByRole('button', { name: 'Deploy on mymlflow' })).toBeTruthy();
    expect(screen.getByText(/The service has no authentication/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'How to deploy on Kubernetes' }));
    expect(screen.getByText(/Apply the kit manifests with kubectl/)).toBeTruthy();
  });
});

describe('In-house deploy and empty states', () => {
  it('promotes only after the confirm dialog', async () => {
    m.trialPromote.mockResolvedValue({ id: 'p1' });
    renderPanel();
    fireEvent.click(screen.getByRole('tab', { name: 'Deploy anywhere' }));
    fireEvent.click(screen.getByRole('button', { name: 'Deploy on mymlflow' }));
    const dlg = await screen.findByRole('dialog');
    fireEvent.click(within(dlg).getByRole('button', { name: 'Cancel' }));
    expect(m.trialPromote).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Deploy on mymlflow' }));
    fireEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Promote and continue' }),
    );
    await waitFor(() => expect(m.trialPromote).toHaveBeenCalledWith('r1', 't1', { name: 'Random Forest' }));
  });

  it('distinguishes baseline-only from no-artifact', () => {
    const qc = new QueryClient();
    const wrap = (t: typeof trials) => (
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <DeployExportPanel runId="r1" workspaceId="ws1" trials={t} />
        </MemoryRouter>
      </QueryClientProvider>
    );
    const { unmount } = render(wrap([trials[0]!]));
    expect(screen.getByText(/Baseline models are reference points/)).toBeTruthy();
    unmount();
    render(wrap([{ ...trials[1]!, has_artifact: false }]));
    expect(screen.getByText(/No stored model is available/)).toBeTruthy();
  });
});

describe('Monitor tab', () => {
  it('shows the key once, then hides it after leaving the tab', async () => {
    m.extCreate.mockResolvedValue({ ...ext, key: 'pcm_SECRETKEY' });
    renderPanel();
    fireEvent.click(screen.getByRole('tab', { name: 'Monitor it' }));
    fireEvent.click(screen.getByRole('button', { name: 'Register deployment' }));
    await screen.findByText(/you won't see this again/i);
    expect(m.extCreate).toHaveBeenCalledWith('ws1', {
      name: 'Random Forest',
      trial_id: 't1',
      platform: 'docker',
    });
    expect((screen.getByLabelText('Ingestion key') as HTMLTextAreaElement).value).toContain('pcm_SECRETKEY');
    expect(JSON.stringify({ ...localStorage })).not.toContain('pcm_SECRETKEY');
    expect(JSON.stringify({ ...sessionStorage })).not.toContain('pcm_SECRETKEY');
    const snippet = (screen.getByLabelText('Python snippet') as HTMLTextAreaElement).value;
    expect(snippet).toContain(MONITOR_URL);
    const env = (screen.getByLabelText('Environment variables') as HTMLTextAreaElement).value;
    expect(env).toContain('PYCARET_MONITOR_URL=');
    expect(env).toContain('PYCARET_MONITOR_KEY=');

    fireEvent.click(screen.getByRole('tab', { name: 'Download' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Monitor it' }));
    await screen.findByRole('button', { name: 'Register deployment' });
    expect(screen.queryByLabelText('Ingestion key')).toBeNull();
  });

  it('rotates after confirm (also while a reveal is open), shows details, deletes after confirm', async () => {
    m.extList.mockResolvedValue([ext, { ...ext, id: 'e2', trial_id: 't2', name: 'other' }]);
    m.extRotate
      .mockResolvedValueOnce({ ...ext, key: 'pcm_ROTATED' })
      .mockResolvedValueOnce({ ...ext, key: 'pcm_ROTATED2' });
    m.extRemove.mockResolvedValue(undefined);
    renderPanel();
    fireEvent.click(screen.getByRole('tab', { name: 'Monitor it' }));
    await screen.findByText('prod-ecs');
    expect(screen.queryByText('other')).toBeNull();

    // Connection details survive without the one-time reveal; key is a placeholder.
    fireEvent.click(screen.getByRole('button', { name: 'Connection details' }));
    expect((screen.getByLabelText('Monitor URL for prod-ecs') as HTMLTextAreaElement).value).toBe(
      MONITOR_URL,
    );
    const env = (screen.getByLabelText('Environment variables for prod-ecs') as HTMLTextAreaElement)
      .value;
    expect(env).toContain('PYCARET_MONITOR_KEY=<your key>');
    expect(
      (screen.getByLabelText('Python snippet for prod-ecs') as HTMLTextAreaElement).value,
    ).toContain(MONITOR_URL);

    const rotateFlow = async (expected: string) => {
      fireEvent.click(screen.getByRole('button', { name: 'Rotate key for prod-ecs' }));
      const dlg = await screen.findByRole('dialog');
      expect(within(dlg).getByText(/stops working immediately/)).toBeTruthy();
      fireEvent.click(within(dlg).getByRole('button', { name: 'Rotate key' }));
      await waitFor(() =>
        expect((screen.getByLabelText('Ingestion key') as HTMLTextAreaElement).value).toBe(expected),
      );
    };
    expect(m.extRotate).not.toHaveBeenCalled();
    await rotateFlow('pcm_ROTATED');
    await rotateFlow('pcm_ROTATED2');
    expect(m.extRotate).toHaveBeenCalledTimes(2);

    fireEvent.click(screen.getByRole('button', { name: 'Delete prod-ecs' }));
    expect(m.extRemove).not.toHaveBeenCalled();
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete deployment' }));
    await waitFor(() => expect(m.extRemove).toHaveBeenCalledWith('e1'));
    await waitFor(() => expect(screen.queryByLabelText('Ingestion key')).toBeNull());
  });
});

describe('CopyField', () => {
  it('shows a long value on one line, whole in the tooltip, and keeps several lines for snippets', () => {
    const url = `https://app.example/api/v1/deployments/${'x'.repeat(120)}/predict`;
    render(
      <>
        <CopyField label="URL" value={url} />
        <CopyField label="Code" value={'a\nb'} multiline />
      </>,
    );
    const field = screen.getByLabelText('URL');
    expect(field.tagName).toBe('INPUT');
    expect(field).toHaveValue(url);
    expect(field).toHaveAttribute('title', url);
    expect(screen.getByLabelText('Code').tagName).toBe('TEXTAREA');
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('copies via the clipboard API', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    render(<CopyField label="Key" value="abc" />);
    fireEvent.click(screen.getByRole('button', { name: 'Copy Key' }));
    await screen.findByText('Copied', { selector: 'button' });
    expect(writeText).toHaveBeenCalledWith('abc');
  });

  it('falls back to execCommand, then shows a manual-copy message on failure', async () => {
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: vi.fn().mockRejectedValue(new Error('denied')) },
      configurable: true,
    });
    const exec = vi.fn().mockReturnValueOnce(true).mockReturnValueOnce(false);
    Object.defineProperty(document, 'execCommand', { value: exec, configurable: true });
    render(<CopyField label="Key" value="abc" />);
    fireEvent.click(screen.getByRole('button', { name: 'Copy Key' }));
    await screen.findByText('Copied', { selector: 'button' });
    expect(exec).toHaveBeenCalledWith('copy');
    fireEvent.click(screen.getByRole('button', { name: 'Copy Key' }));
    await screen.findByText(/Copy failed - select the text and copy it manually/);
  });
});
