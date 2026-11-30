import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', async (original) => ({
  ...(await original<typeof import('@/api/endpoints')>()),
  publicFormsApi: {
    get: vi.fn(),
    create: vi.fn(),
    patch: vi.fn(),
    rotate: vi.fn(),
    remove: vi.fn(),
    setLogo: vi.fn(),
    removeLogo: vi.fn(),
  },
}));

import { publicFormsApi } from '@/api/endpoints';
import { PublicFormCard } from '@/components/deploy/PublicFormCard';
import type { PublicForm, PublicFormState } from '@/api/types';

const form: PublicForm = {
  id: 'f1',
  deployment_id: 'd1',
  enabled: true,
  title: 'Loan check',
  description: '',
  has_logo: false,
  fields: [
    { key: 'f0', column: 'age', kind: 'number', label: 'Age', help: '', hidden: false, default: 49, integer: true },
    {
      key: 'f1',
      column: 'city',
      kind: 'choice',
      label: 'City',
      help: '',
      hidden: false,
      default: 'lima',
      options: ['lima', 'quito'],
    },
  ],
  decision: null,
  task: 'classification',
  classes: ['approve', 'reject'],
  predictions_total: 12,
  predictions_month: 5,
  month_cap: 300,
  last_used_at: null,
  created_at: '2026-11-30T10:00:00Z',
  token_rotated_at: null,
};

function setup(state: Partial<PublicFormState> = {}, canWrite = true, active = true) {
  vi.mocked(publicFormsApi.get).mockResolvedValue({
    form: null,
    sharing_enabled: true,
    available: true,
    ...state,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <PublicFormCard deploymentId="d1" active={active} canWrite={canWrite} />
    </QueryClientProvider>,
  );
}

describe('PublicFormCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('creates the form and shows the link once', async () => {
    vi.mocked(publicFormsApi.create).mockResolvedValue({
      ...form,
      enabled: false,
      token: 'tok',
      path: '/f/tok',
      url: 'https://app.test/f/tok',
    });
    setup();
    const create = await screen.findByRole('button', { name: 'Create public form' });
    // After creating, the card reloads and now finds the form.
    vi.mocked(publicFormsApi.get).mockResolvedValue({
      form: { ...form, enabled: false },
      sharing_enabled: true,
      available: true,
    });
    await userEvent.click(create);
    expect(await screen.findByDisplayValue('https://app.test/f/tok')).toBeInTheDocument();
    expect(screen.getByText(/shown only once/)).toBeInTheDocument();
    // A new form is private until it is published.
    expect(screen.getByText(/Not published yet/)).toBeInTheDocument();
  });

  it('publishes a form that is not public yet', async () => {
    vi.mocked(publicFormsApi.patch).mockResolvedValue(form);
    setup({ form: { ...form, enabled: false } });
    await userEvent.click(await screen.findByRole('button', { name: 'Publish' }));
    await waitFor(() => expect(publicFormsApi.patch).toHaveBeenCalledWith('d1', { enabled: true }));
  });

  it('shows the choices people will see so they can be reviewed', async () => {
    setup({ form });
    await userEvent.click(await screen.findByRole('button', { name: 'Edit form' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Choices people will see: lima, quito')).toBeInTheDocument();
  });

  it('says why a form cannot be made', async () => {
    setup({ sharing_enabled: false });
    expect(await screen.findByText(/Public links are turned off/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Create public form' })).toBeNull();
  });

  it('read-only members see the numbers but no buttons', async () => {
    setup({ form }, false);
    expect(await screen.findByText('12')).toBeInTheDocument();
    expect(screen.getByText('5 of 300')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Edit form' })).toBeNull();
  });

  it('turns the form off and replaces the link after a confirmation', async () => {
    vi.mocked(publicFormsApi.patch).mockResolvedValue({ ...form, enabled: false });
    vi.mocked(publicFormsApi.rotate).mockResolvedValue({
      ...form,
      token: 'new',
      path: '/f/new',
      url: 'https://app.test/f/new',
    });
    setup({ form });
    await userEvent.click(await screen.findByRole('button', { name: 'Turn off' }));
    await waitFor(() => expect(publicFormsApi.patch).toHaveBeenCalledWith('d1', { enabled: false }));
    await userEvent.click(screen.getByRole('button', { name: 'New link' }));
    expect(publicFormsApi.rotate).not.toHaveBeenCalled();
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Make new link' }));
    expect(await screen.findByDisplayValue('https://app.test/f/new')).toBeInTheDocument();
  });

  it('saves renamed and hidden questions with their fixed value', async () => {
    vi.mocked(publicFormsApi.patch).mockResolvedValue(form);
    setup({ form });
    await userEvent.click(await screen.findByRole('button', { name: 'Edit form' }));
    const dialog = await screen.findByRole('dialog');
    const label = within(dialog).getByLabelText('Question age');
    await userEvent.clear(label);
    await userEvent.type(label, 'Your age');
    await userEvent.click(within(dialog).getByRole('switch', { name: 'Hide City from the form' }));
    await userEvent.selectOptions(within(dialog).getByLabelText('Fixed value city'), 'quito');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(publicFormsApi.patch).toHaveBeenCalled());
    const body = vi.mocked(publicFormsApi.patch).mock.calls[0]![1];
    expect(body.fields).toEqual([
      { key: 'f0', label: 'Your age', help: '', hidden: false },
      { key: 'f1', label: 'City', help: '', hidden: true, default: 'quito' },
    ]);
    expect(body.decision).toBeNull();
  });

  it('cannot save with every question hidden', async () => {
    setup({ form });
    await userEvent.click(await screen.findByRole('button', { name: 'Edit form' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('switch', { name: 'Hide Age from the form' }));
    await userEvent.click(within(dialog).getByRole('switch', { name: 'Hide City from the form' }));
    expect(within(dialog).getByRole('button', { name: 'Save changes' })).toBeDisabled();
    expect(within(dialog).getByText('At least one question must stay visible.')).toBeInTheDocument();
  });

  it('sends the decision when it is on', async () => {
    vi.mocked(publicFormsApi.patch).mockResolvedValue(form);
    setup({ form });
    await userEvent.click(await screen.findByRole('button', { name: 'Edit form' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('switch', { name: 'Show a decision' }));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(publicFormsApi.patch).toHaveBeenCalled());
    expect(vi.mocked(publicFormsApi.patch).mock.calls[0]![1].decision).toEqual({
      positive_class: 'approve',
      threshold: 0.5,
      yes_text: 'Yes',
      no_text: 'No',
    });
  });
});
