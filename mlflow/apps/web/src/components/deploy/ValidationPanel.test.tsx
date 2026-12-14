import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { DeploymentValidation, ModelValidation, ValidationFinding } from '@/api/types';
import { ValidationInbox, ValidationOverrideBanner, ValidationPanel } from './ValidationPanel';

const forDeployment = vi.fn();
const list = vi.fn();
const request = vi.fn();
const decide = vi.fn();
const respond = vi.fn();
const recheck = vi.fn();
const addFinding = vi.fn();

vi.mock('@/api/endpoints', () => ({
  validationApi: {
    forDeployment: (id: string) => forDeployment(id),
    list: (ws: string) => list(ws),
    request: (ws: string, body: unknown) => request(ws, body),
    decide: (id: string, d: string, r: string) => decide(id, d, r),
    respond: (id: string, r: string) => respond(id, r),
    recheck: (id: string, o: string, n?: string) => recheck(id, o, n),
    addFinding: (id: string, b: unknown) => addFinding(id, b),
  },
}));

const person = { id: 'u-1', name: 'Val', email: 'val@example.com' };

function finding(over: Partial<ValidationFinding> = {}): ValidationFinding {
  return {
    id: 'f-1',
    validation_id: 'v-1',
    seq: 1,
    severity: 'high',
    text: 'PSI above 0.25 on income',
    due_date: null,
    overdue: false,
    owner: null,
    created_by: person,
    created_at: '2026-12-09T10:00:00Z',
    status: 'open',
    response: null,
    closed_by: null,
    closed_at: null,
    ...over,
  };
}

function validation(over: Partial<ModelValidation> = {}): ModelValidation {
  return {
    id: 'v-1',
    workspace_id: 'w-1',
    pipeline_id: 'p-1',
    registered_model_version_id: null,
    model_label: 'scoring v1',
    state: 'open',
    requested_by: null,
    request_note: null,
    created_at: '2026-12-09T10:00:00Z',
    decided_by: null,
    decided_at: null,
    rationale: null,
    conditions: null,
    builders: [],
    counts: { findings: 1, open: 1, open_high: 1 },
    can_validate: false,
    is_builder: false,
    findings: [finding()],
    chain_ok: true,
    ...over,
  };
}

function summary(over: Partial<DeploymentValidation> = {}): DeploymentValidation {
  return {
    deployment_id: 'd-1',
    endpoint_slug: 'scoring',
    pipeline_id: 'p-1',
    registered_model_version_id: null,
    required: true,
    status: 'none',
    validation: null,
    open_validation_id: null,
    override: null,
    is_validator: false,
    validators: [person],
    project_scoped: false,
    ...over,
  };
}

function mount(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>{ui}</QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  forDeployment.mockResolvedValue(summary());
  list.mockResolvedValue([validation({ can_validate: true })]);
  request.mockResolvedValue(validation());
  decide.mockResolvedValue(validation({ state: 'approved' }));
  respond.mockResolvedValue(finding({ status: 'responded' }));
  recheck.mockResolvedValue(finding({ status: 'closed' }));
});

describe('ValidationPanel', () => {
  it('asks for a validation of the served model', async () => {
    mount(<ValidationPanel deploymentId="d-1" workspaceId="w-1" canWrite />);
    expect(await screen.findByText('Not validated yet')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Ask for validation' }));
    await waitFor(() =>
      expect(request).toHaveBeenCalledWith('w-1', { pipeline_id: 'p-1', registered_model_version_id: null }),
    );
  });

  it('says nothing is required when the workspace does not require it', async () => {
    forDeployment.mockResolvedValue(summary({ required: false, status: 'not_required' }));
    mount(<ValidationPanel deploymentId="d-1" workspaceId="w-1" canWrite />);
    expect(await screen.findByText(/does not require independent validation/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Ask for validation' })).not.toBeInTheDocument();
  });

  it('lets the validator decide with a rationale of 10 characters', async () => {
    forDeployment.mockResolvedValue(
      summary({ status: 'open', is_validator: true, validation: validation({ can_validate: true }) }),
    );
    mount(<ValidationPanel deploymentId="d-1" workspaceId="w-1" canWrite={false} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Decide' }));
    const dialog = screen.getByRole('dialog');
    const confirm = within(dialog).getByRole('button', { name: 'Decide' });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText(/^Rationale/), 'reviewed it all');
    await userEvent.click(confirm);
    await waitFor(() => expect(decide).toHaveBeenCalledWith('v-1', 'approve', 'reviewed it all'));
  });

  it('lets the builder answer a finding but not close it', async () => {
    forDeployment.mockResolvedValue(summary({ status: 'open', validation: validation() }));
    mount(<ValidationPanel deploymentId="d-1" workspaceId="w-1" canWrite />);
    expect(await screen.findByText('PSI above 0.25 on income')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Close' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Answer' }));
    const dialog = screen.getByRole('dialog');
    await userEvent.type(within(dialog).getByRole('textbox'), 'removed the column');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Send answer' }));
    await waitFor(() => expect(respond).toHaveBeenCalledWith('f-1', 'removed the column'));
  });

  it('shows the emergency override prominently', async () => {
    forDeployment.mockResolvedValue(
      summary({
        override: {
          id: 'o-1',
          action: 'deploy',
          reason: 'fraud spike',
          slug: 'scoring',
          model: null,
          pipeline_id: 'p-1',
          deployment_id: null,
          by: { id: 'u-9', name: 'Boss', email: 'b@example.com' },
          at: '2026-12-09T11:00:00Z',
        },
      }),
    );
    mount(<ValidationPanel deploymentId="d-1" workspaceId="w-1" canWrite />);
    expect(await screen.findByTestId('validation-override-banner')).toHaveTextContent(/fraud spike/);
  });
});

describe('ValidationOverrideBanner', () => {
  it('renders nothing without an override', () => {
    const { container } = render(<ValidationOverrideBanner override={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('ValidationInbox', () => {
  it('lists validations and marks the ones waiting for you', async () => {
    mount(<ValidationInbox workspaceId="w-1" />);
    expect(await screen.findByText('scoring v1')).toBeInTheDocument();
    expect(screen.getByText('Waiting for you')).toBeInTheDocument();
  });

  it('is hidden when there are none', async () => {
    list.mockResolvedValue([]);
    const { container } = mount(<ValidationInbox workspaceId="w-1" />);
    await waitFor(() => expect(list).toHaveBeenCalled());
    expect(container.querySelector('[data-testid="validation-row"]')).toBeNull();
  });
});
