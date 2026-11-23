import { describe, expect, it, vi } from 'vitest';
import type { ReactElement } from 'react';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { i18n } from '@/i18n';
import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, PipelineStepPreviewResponse, StepCard } from '@/api/types';
import { StepWizard, type StepWizardProps } from './StepWizard';

// The wizard flows click through four slides; give them room on a busy machine.
vi.setConfig({ testTimeout: 30_000 });

function col(name: string, kind: DatasetColumn['kind'], missing_pct = 0): DatasetColumn {
  return {
    name,
    dtype: kind === 'numeric' ? 'float64' : 'object',
    kind,
    missing: 0,
    missing_pct,
    unique: 4,
    cardinality_pct: 0.1,
    is_constant: false,
    is_id_like: false,
    stats: null,
    histogram: [],
    top_values: [],
    sample_values: ['a', 'b'],
  };
}

const SCALER: StepCard = {
  id: 'standard_scaler',
  name: 'Standard scaler',
  category: 'scaling',
  description: 'Z-score scale numeric columns.',
  applicable_dtypes: ['numeric'],
  param_schema: [
    {
      name: 'quantile',
      kind: 'float',
      default: 0.5,
      description: 'Which quantile to centre on.',
      choices: null,
      minimum: 0,
      maximum: 1,
      required: true,
      group: '',
    },
  ],
  changes_columns: false,
};
const ONE_HOT: StepCard = {
  id: 'one_hot_encoding',
  name: 'One-hot encoding',
  category: 'encoding',
  description: 'One column per category.',
  applicable_dtypes: ['categorical'],
  accepted_dtypes: ['categorical'],
  param_schema: [],
  changes_columns: true,
};
const IMPUTE: StepCard = {
  id: 'imputation',
  name: 'Imputation',
  category: 'imputation',
  description: 'Fill missing values.',
  applicable_dtypes: ['numeric', 'categorical'],
  param_schema: [
    {
      name: 'strategy',
      kind: 'enum',
      default: 'mean',
      description: 'Imputation strategy.',
      choices: ['mean', 'median', 'most_frequent'],
      minimum: null,
      maximum: null,
      required: true,
      group: '',
    },
  ],
  changes_columns: false,
};
const DROP: StepCard = {
  id: 'drop_columns',
  name: 'Drop columns',
  category: 'structural',
  description: 'Remove columns.',
  applicable_dtypes: ['any'],
  param_schema: [],
  changes_columns: true,
};
const CATALOG = [SCALER, ONE_HOT, IMPUTE, DROP];
const BY_ID = new Map(CATALOG.map((c) => [c.id, c]));
const COLUMNS = [col('age', 'numeric', 0.2), col('fare', 'numeric'), col('city', 'categorical'), col('target', 'numeric')];

const OK_PREVIEW: PipelineStepPreviewResponse = {
  status: 'ok',
  error: null,
  message: null,
  input_columns: ['age', 'fare', 'city'],
  output_columns: ['age', 'fare', 'city'],
  added_columns: [],
  removed_columns: [],
  before: { columns: ['age'], rows: [[10], [null]] },
  after: { columns: ['age'], rows: [[-1.5], [0.25]] },
  sample_rows: 120,
};

function renderWizard(over: Partial<StepWizardProps> = {}) {
  const props: StepWizardProps = {
    mode: 'add',
    initial: null,
    steps: [],
    catalog: CATALOG,
    catalogById: BY_ID,
    profileColumns: COLUMNS,
    ctx: { isForecast: false, target: 'target', dateColumn: null },
    onPreview: vi.fn().mockResolvedValue(OK_PREVIEW),
    onSubmit: vi.fn(),
    onCancel: vi.fn(),
    ...over,
  };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const ui: ReactElement = (
    <QueryClientProvider client={qc}>
      <StepWizard {...props} />
    </QueryClientProvider>
  );
  return { ...render(ui), props };
}

describe('<StepWizard>', () => {
  it('walks columns -> transformation -> settings -> preview and emits a spec step', async () => {
    const user = userEvent.setup();
    const { props } = renderWizard();

    // 1. Columns, with type badges from the profile.
    expect(screen.getByRole('heading', { name: /which columns/i })).toBeInTheDocument();
    const age = screen.getByRole('checkbox', { name: /^age/ });
    expect(age).toHaveAccessibleName(expect.stringMatching(/numeric/));
    await user.click(age);
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    // 2. Transformation: only steps that fit numeric columns are offered.
    const group = screen.getByRole('radiogroup', { name: /transformations/i });
    expect(within(group).getByRole('radio', { name: /standard scaler/i })).toBeInTheDocument();
    expect(within(group).queryByRole('radio', { name: /one-hot/i })).not.toBeInTheDocument();
    expect(screen.getByText(/not available for this selection \(1\)/i)).toBeInTheDocument();
    expect(screen.getByText(/works on categorical columns; the selection includes numeric/i)).toBeInTheDocument();
    await user.click(within(group).getByRole('radio', { name: /standard scaler/i }));
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    // 3. Settings: defaults pre-filled, "?" tooltip, inline validation.
    const quantile = screen.getByRole('spinbutton', { name: 'quantile' });
    expect(quantile).toHaveValue(0.5);
    expect(screen.getByRole('button', { name: 'About quantile' })).toBeInTheDocument();
    await user.clear(quantile);
    await user.type(quantile, '3');
    expect(await screen.findByText('Must be at most 1.')).toBeInTheDocument();
    expect(quantile).toHaveAttribute('aria-invalid', 'true');
    await user.click(screen.getByRole('button', { name: /^next$/i }));
    expect(screen.getByRole('heading', { name: 'Settings' })).toBeInTheDocument();
    expect(screen.getByText(/fix the highlighted settings/i)).toBeInTheDocument();
    await user.clear(quantile);
    await user.type(quantile, '0.75');
    await user.click(screen.getByRole('button', { name: /^next$/i }));

    // 4. Preview: before / after sample from the endpoint.
    expect(await screen.findByText(/fitted on 120 sample rows/i)).toBeInTheDocument();
    expect(screen.getByRole('table', { name: /before/i })).toHaveTextContent('10');
    expect(screen.getByRole('table', { name: /after/i })).toHaveTextContent('-1.5');
    expect(props.onPreview).toHaveBeenCalledTimes(1);
    const [previewSteps, stepId] = (props.onPreview as ReturnType<typeof vi.fn>).mock.calls[0]!;
    expect(previewSteps).toEqual([
      { id: stepId, type: 'standard_scaler', columns: ['age'], params: { quantile: 0.75 }, enabled: true },
    ]);

    await user.click(screen.getByRole('button', { name: /add to pipeline/i }));
    expect(props.onSubmit).toHaveBeenCalledWith({
      id: stepId,
      type: 'standard_scaler',
      columns: ['age'],
      params: { quantile: 0.75 },
      enabled: true,
    });
  });

  it('explains why the target and already-consumed columns cannot be picked', () => {
    renderWizard({ steps: [{ id: 's1', type: 'one_hot_encoding', columns: ['city'], params: {}, enabled: true }] });
    const target = screen.getByRole('checkbox', { name: /^target/ });
    expect(target).toBeDisabled();
    expect(target).toHaveAccessibleDescription(/the model predicts it/i);
    const city = screen.getByRole('checkbox', { name: /^city/ });
    expect(city).toBeDisabled();
    expect(city).toHaveAccessibleDescription('Already replaced by step 1 (One-hot encoding).');
  });

  it('time series: never mixes the target series with other columns', async () => {
    const user = userEvent.setup();
    renderWizard({ ctx: { isForecast: true, target: 'target', dateColumn: 'city' } });
    expect(screen.getByRole('checkbox', { name: /^city/ })).toHaveAccessibleDescription(/date index/i);
    await user.click(screen.getByRole('checkbox', { name: /^target/ }));
    await user.click(screen.getByRole('checkbox', { name: /^age/ }));
    expect(screen.getByText(/cannot transform other columns too/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /^next$/i }));
    expect(screen.getByRole('heading', { name: /which columns/i })).toBeInTheDocument();
  });

  it('keyboard: Enter advances, arrows pick a transformation, Esc closes', async () => {
    const user = userEvent.setup();
    const { props } = renderWizard();
    await user.click(screen.getByRole('checkbox', { name: /^fare/ }));
    await user.keyboard('{Enter}');
    const radios = within(screen.getByRole('radiogroup')).getAllByRole('radio');
    radios[0]!.focus();
    await user.keyboard('{ArrowDown}');
    expect(radios[1]).toHaveFocus();
    expect(radios[1]).toHaveAttribute('aria-checked', 'true');
    await user.keyboard('{ArrowUp}{Enter}');
    expect(screen.getByRole('heading', { name: 'Settings' })).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(props.onCancel).toHaveBeenCalled();
  });

  it('blocks Add when the server would reject the step', async () => {
    const user = userEvent.setup();
    const { props } = renderWizard({
      mode: 'edit',
      initial: { id: 's9', type: 'drop_columns', columns: ['fare'], params: {}, enabled: true },
      steps: [{ id: 's9', type: 'drop_columns', columns: ['fare'], params: {}, enabled: true }],
      startAt: 'preview',
      onPreview: vi.fn().mockResolvedValue({
        ...OK_PREVIEW,
        status: 'invalid',
        error: { step_id: 's9', message: 'columns [fare] do not exist' },
      }),
    });
    expect(await screen.findByRole('alert')).toHaveTextContent(/server would reject this step: columns \[fare\]/i);
    const save = screen.getByRole('button', { name: /save step/i });
    expect(save).toHaveAttribute('aria-disabled', 'true');
    await user.click(save);
    expect(props.onSubmit).not.toHaveBeenCalled();
  });

  it('edits in place and keeps the step id', async () => {
    const user = userEvent.setup();
    const existing: PipelineSpecStep = {
      id: 's1',
      type: 'standard_scaler',
      columns: ['age'],
      params: { quantile: 0.5 },
      enabled: true,
    };
    const { props } = renderWizard({ mode: 'edit', initial: existing, steps: [existing] });
    expect(screen.getByRole('heading', { name: 'Edit step 1: Standard scaler' })).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /^age/ })).toBeChecked();
    await user.click(screen.getByRole('checkbox', { name: /^fare/ }));
    await user.click(screen.getByRole('button', { name: /save step/i }));
    expect(props.onSubmit).toHaveBeenCalledWith({ ...existing, columns: ['age', 'fare'] });
  });

  it('says when no preview is available and still lets the step be added', async () => {
    const user = userEvent.setup();
    const { props } = renderWizard({
      initial: { id: 'r1', type: 'drop_columns', columns: ['fare'], params: {}, enabled: true },
      startAt: 'preview',
      onPreview: undefined,
    });
    expect(screen.getByText(/preview is not available/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /add to pipeline/i }));
    expect(props.onSubmit).toHaveBeenCalledWith(expect.objectContaining({ id: 'r1', columns: ['fare'] }));
  });

  it('an API without the preview endpoint is not an error', async () => {
    const user = userEvent.setup();
    const { props } = renderWizard({
      initial: { id: 'r1', type: 'drop_columns', columns: ['fare'], params: {}, enabled: true },
      startAt: 'preview',
      onPreview: vi.fn().mockRejectedValue(Object.assign(new Error('Not Found'), { response: { status: 404 } })),
    });
    expect(await screen.findByText(/does not offer previews yet/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /add to pipeline/i }));
    expect(props.onSubmit).toHaveBeenCalled();
  });

  it('shows new and removed columns', async () => {
    renderWizard({
      initial: { id: 'r1', type: 'one_hot_encoding', columns: ['city'], params: {}, enabled: true },
      startAt: 'preview',
      onPreview: vi.fn().mockResolvedValue({
        ...OK_PREVIEW,
        added_columns: ['city_paris', 'city_rome'],
        removed_columns: ['city'],
        after: { columns: ['city_paris', 'city_rome'], rows: [[1, 0]] },
      }),
    });
    expect(await screen.findByText('New columns (2)')).toBeInTheDocument();
    expect(screen.getByText('Removed columns (1)')).toBeInTheDocument();
  });

  it('disables columns the chosen transformation cannot run on, with the reason', () => {
    const existing: PipelineSpecStep = {
      id: 's1',
      type: 'standard_scaler',
      columns: ['age'],
      params: { quantile: 0.5 },
      enabled: true,
    };
    renderWizard({ mode: 'edit', initial: existing, steps: [existing] });
    const city = screen.getByRole('checkbox', { name: /^city/ });
    expect(city).toBeDisabled();
    expect(city).toHaveAccessibleDescription(
      'Not available: Standard scaler with these settings works on numeric, boolean columns, and this one is categorical.',
    );
    expect(screen.getByRole('checkbox', { name: /^fare/ })).toBeEnabled();
    // "All categorical" is not offered for a step that cannot take them.
    expect(screen.queryByRole('button', { name: /all categorical/i })).not.toBeInTheDocument();
  });

  it('prunes selected columns a changed setting makes incompatible', async () => {
    const user = userEvent.setup();
    const existing: PipelineSpecStep = {
      id: 's1',
      type: 'imputation',
      columns: ['age', 'city'],
      params: { strategy: 'most_frequent' },
      enabled: true,
    };
    const { props } = renderWizard({ mode: 'edit', initial: existing, steps: [existing] });
    // most_frequent takes categoricals: both stay pickable.
    expect(screen.getByRole('checkbox', { name: /^city/ })).toBeEnabled();
    await user.click(screen.getByRole('button', { name: /^next$/i }));
    await user.click(screen.getByRole('button', { name: /^next$/i }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'strategy' }), 'mean');
    // Back on the columns slide, the categorical column is gone and blocked.
    await user.click(screen.getByRole('button', { name: /^back$/i }));
    await user.click(screen.getByRole('button', { name: /^back$/i }));
    expect(screen.getByRole('checkbox', { name: /^city/ })).not.toBeChecked();
    expect(screen.getByRole('checkbox', { name: /^city/ })).toBeDisabled();
    expect(screen.getByRole('checkbox', { name: /^age/ })).toBeChecked();
    expect(props.onSubmit).not.toHaveBeenCalled();
  });

  it('keeps imputation on categoricals offered and starts it on a strategy that fits', async () => {
    const user = userEvent.setup();
    renderWizard();
    await user.click(screen.getByRole('checkbox', { name: /^city/ }));
    await user.click(screen.getByRole('button', { name: /^next$/i }));
    const group = screen.getByRole('radiogroup', { name: /transformations/i });
    await user.click(within(group).getByRole('radio', { name: /imputation/i }));
    await user.click(screen.getByRole('button', { name: /^next$/i }));
    expect(screen.getByRole('combobox', { name: 'strategy' })).toHaveValue('most_frequent');
  });

  it('speaks Spanish', async () => {
    await i18n.changeLanguage('es');
    renderWizard();
    expect(screen.getByRole('heading', { name: '¿Qué columnas debe transformar este paso?' })).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /^target/ })).toHaveAccessibleDescription(
      /el modelo la predice/i,
    );
    const existing: PipelineSpecStep = {
      id: 's1',
      type: 'standard_scaler',
      columns: ['age'],
      params: { quantile: 0.5 },
      enabled: true,
    };
    cleanup();
    renderWizard({ mode: 'edit', initial: existing, steps: [existing] });
    expect(screen.getByRole('checkbox', { name: /^city/ })).toHaveAccessibleDescription(
      /No disponible: Standard scaler con estos ajustes funciona con columnas/i,
    );
    await waitFor(() => expect(screen.getByRole('button', { name: 'Siguiente' })).toBeInTheDocument());
  });
});
