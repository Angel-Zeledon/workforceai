import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { DatasetColumn } from '@/api/endpoints';
import type { PipelineSpecStep, PipelineStepPreviewResponse, StepCard, StepRecommendation } from '@/api/types';
import { setLanguage } from '@/i18n';
import { ColumnBoard } from './ColumnBoard';
import { newColumnsKey, stepProblems } from './columnBoard.helpers';
import { StepEditor } from './StepEditor';
import { StepList } from './StepList';
import { moveStep } from './PipelineStudio.helpers';
import { stepsWithDraft, type WizardContext } from './stepWizard.helpers';
import { useOpText } from './useOpText';
import { useProblemText } from './useProblemText';

// Several clicks per test; give them room on a busy machine.
vi.setConfig({ testTimeout: 30_000 });

function col(name: string, kind: DatasetColumn['kind'], over: Partial<DatasetColumn> = {}): DatasetColumn {
  return {
    name,
    dtype: kind === 'numeric' ? 'float64' : 'object',
    kind,
    missing: 0,
    missing_pct: 0,
    unique: 12,
    cardinality_pct: 0.1,
    is_constant: false,
    is_id_like: false,
    stats: null,
    histogram: [],
    top_values: [],
    sample_values: ['a', 'b', 'a', null],
    ...over,
  };
}

function card(id: string, over: Partial<StepCard> = {}): StepCard {
  return {
    id,
    name: id,
    category: 'scaling',
    description: '',
    applicable_dtypes: ['numeric'],
    param_schema: [],
    changes_columns: false,
    ...over,
  };
}

const CARDS: StepCard[] = [
  card('imputation', {
    category: 'imputation',
    applicable_dtypes: ['numeric', 'categorical'],
    param_schema: [
      { name: 'strategy', kind: 'enum', default: 'mean', description: '', choices: ['mean', 'median', 'most_frequent', 'constant'], minimum: null, maximum: null, required: true, group: '' },
      { name: 'fill_value', kind: 'string', default: null, description: 'The value.', choices: null, minimum: null, maximum: null, required: false, group: '' },
    ],
  }),
  card('standard_scaler'),
  card('minmax_scaler'),
  card('winsorization', {
    category: 'outliers',
    param_schema: [
      { name: 'limits', kind: 'float', default: 0.05, description: 'Share to cap.', choices: null, minimum: 0, maximum: 0.5, required: true, group: '' },
    ],
  }),
  card('one_hot_encoding', { category: 'encoding', applicable_dtypes: ['categorical'], accepted_dtypes: ['categorical', 'numeric'], changes_columns: true }),
  card('drop_columns', { category: 'structural', applicable_dtypes: ['any'], changes_columns: true }),
  card('rename_columns', {
    category: 'structural',
    applicable_dtypes: ['any'],
    changes_columns: true,
    param_schema: [{ name: 'mapping', kind: 'unknown', default: {}, description: '', choices: null, minimum: null, maximum: null, required: true, group: '' }],
  }),
  card('pca', { category: 'dimensionality', changes_columns: true }),
];
const BY_ID = new Map(CARDS.map((c) => [c.id, c]));
const COLUMNS = [
  col('age', 'numeric', { missing_pct: 0.2 }),
  col('fare', 'numeric'),
  col('city', 'categorical'),
  col('code', 'numeric', { is_id_like: true }),
  col('y', 'numeric'),
];
const CTX: WizardContext = { isForecast: false, target: 'y', dateColumn: null };
const PREVIEW: PipelineStepPreviewResponse = {
  status: 'ok',
  error: null,
  message: null,
  input_columns: ['age'],
  output_columns: ['age'],
  added_columns: [],
  removed_columns: [],
  before: { columns: ['age'], rows: [[10], [null]] },
  after: { columns: ['age'], rows: [[-1], [0]] },
  sample_rows: 100,
};

function step(id: string, type: string, columns: string[], params: Record<string, unknown> = {}): PipelineSpecStep {
  return { id, type, columns, params, enabled: true };
}

let current: PipelineSpecStep[] = [];
const brief = () => current.map((s) => `${s.type}(${s.columns.join(',')})`);
const onUndo = vi.fn();
const onPreview = vi.fn();

/** The board, the list and the step editor wired as the page wires them. */
function Host({ initial, recommendations = [] }: { initial: PipelineSpecStep[]; recommendations?: StepRecommendation[] }) {
  const [steps, setSteps] = useState(initial);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState<PipelineSpecStep | null>(null);
  const [newColumns, setNewColumns] = useState<Record<string, string[]>>({});
  current = steps;
  const text = useOpText(BY_ID);
  const problemText = useProblemText();
  const step = steps.find((s) => s.id === editing) ?? null;
  const shown = draft ?? step;
  const problem = shown
    ? stepProblems(stepsWithDraft(steps, shown, shown.id), COLUMNS, BY_ID, CTX)[shown.id]
    : undefined;
  const open = (id: string) => {
    setDraft(null);
    setEditing(id);
  };
  return (
    <>
      <StepList
        steps={steps}
        text={text}
        activeStepId={editing}
        problems={Object.fromEntries(
          Object.entries(stepProblems(steps, COLUMNS, BY_ID, CTX)).map(([id, p]) => [id, problemText(p)]),
        )}
        unfinished={new Set()}
        onOpen={open}
        onMove={(a, b) => setSteps(moveStep(steps, a, b))}
        onRemove={(id) => setSteps(steps.filter((s) => s.id !== id))}
        onDuplicate={vi.fn()}
        onToggleEnabled={vi.fn()}
      />
      {step && shown ? (
        <StepEditor
          step={step}
          draft={shown}
          steps={steps}
          catalog={CARDS}
          catalogById={BY_ID}
          profileColumns={COLUMNS}
          ctx={CTX}
          text={text}
          problem={problem ? problemText(problem) : null}
          onPreview={onPreview}
          onDraft={setDraft}
          onSave={() => {
            setSteps(steps.map((s) => (s.id === shown.id ? shown : s)));
            setEditing(null);
          }}
          onCancel={() => setEditing(null)}
          onBack={() => setEditing(null)}
          onRemove={vi.fn()}
        />
      ) : (
        <ColumnBoard
          steps={steps}
          profileColumns={COLUMNS}
          catalog={CARDS}
          catalogById={BY_ID}
          ctx={CTX}
          text={text}
          recommendations={recommendations}
          problems={{}}
          newColumns={newColumns}
          onPreview={onPreview}
          onPreviewResult={(id, c, r) => setNewColumns({ ...newColumns, [newColumnsKey(id, c)]: r.added_columns })}
          onChange={(next, message) => {
            setSteps(next);
            if (message) onUndo(message);
          }}
          onOpenStep={open}
        />
      )}
    </>
  );
}

function setup(initial: PipelineSpecStep[] = [], recommendations: StepRecommendation[] = []) {
  onUndo.mockReset();
  onPreview.mockReset();
  onPreview.mockResolvedValue(PREVIEW);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <Host initial={initial} recommendations={recommendations} />
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

const row = (name: string) => screen.getByRole('row', { name: new RegExp(`(Select|Seleccionar) ${name}\\b|^${name}\\b`) });
const choose = (name: string) => screen.getByRole('button', { name: `Choose a transformation for ${name}` });
const picker = () => screen.getByTestId('operation-picker');
const option = (name: RegExp) => within(picker()).getByRole('button', { name });

afterEach(async () => {
  await act(() => setLanguage('en'));
});

describe('<ColumnBoard>', () => {
  it('shows one row per column: type, values, gaps, badges and what happens to it', () => {
    setup([step('a', 'imputation', ['age'], { strategy: 'median' }), step('b', 'standard_scaler', ['age', 'fare'])]);
    const age = row('age');
    expect(within(age).getByText('Number')).toBeInTheDocument();
    expect(within(age).getByText('a, b')).toBeInTheDocument();
    expect(within(age).getByText('20% empty')).toBeInTheDocument();
    const chips = within(age).getAllByRole('button', { name: /step \d/ });
    expect(chips.map((c) => c.textContent)).toEqual(['Fill missing: median', 'Standardise']);
    expect(within(row('city')).getByText('No changes')).toBeInTheDocument();
    expect(within(row('code')).getByText('Looks like an ID')).toBeInTheDocument();
  });

  it('the target is there, says why it is not transformed and offers nothing', () => {
    setup();
    const y = row('y');
    expect(within(y).getByText('Target')).toBeInTheDocument();
    expect(within(y).getByText(/what the models predict/)).toBeInTheDocument();
    expect(within(y).queryAllByRole('button').filter((b) => !b.hasAttribute('data-tooltip-trigger'))).toHaveLength(0);
    expect(within(y).queryByRole('checkbox')).toBeNull();
  });

  it('choosing applies at once, in place, and the focus lands on the new chip', async () => {
    const user = setup();
    await user.click(choose('age'));
    expect(choose('age')).toHaveAttribute('aria-expanded', 'true');
    expect(screen.queryByRole('dialog')).toBeNull();
    await user.click(option(/^Standardise/));
    expect(brief()).toEqual(['standard_scaler(age)']);
    expect(screen.queryByTestId('operation-picker')).toBeNull();
    expect(screen.getByRole('button', { name: /Standardise, step 1: change it for age/ })).toHaveFocus();
  });

  it('offers only what is valid, in plain groups, with the unusual ones folded', async () => {
    const user = setup();
    await user.click(choose('city'));
    expect(within(picker()).getByRole('group', { name: 'Fill missing values' })).toBeInTheDocument();
    expect(within(picker()).queryByRole('button', { name: /^Standardise/ })).toBeNull();
    expect(within(picker()).queryByRole('button', { name: /average/ })).toBeNull();
    await user.click(choose('age'));
    expect(within(picker()).queryByRole('button', { name: /^One-hot/ })).toBeNull();
    await user.click(within(picker()).getByRole('button', { name: /Show 1 less common option/ }));
    expect(option(/^One-hot/)).toBeInTheDocument();
  });

  it('only one row is open at a time', async () => {
    const user = setup();
    await user.click(choose('age'));
    await user.click(choose('fare'));
    expect(screen.getAllByTestId('operation-picker')).toHaveLength(1);
    expect(choose('age')).toHaveAttribute('aria-expanded', 'false');
  });

  it('picking another scaler swaps it, and says so', async () => {
    const user = setup([step('b', 'standard_scaler', ['age', 'fare'])]);
    await user.click(choose('age'));
    expect(option(/^Standardise/)).toHaveAttribute('aria-pressed', 'true');
    expect(within(picker()).getByRole('group', { name: /^Scale numbers/ })).toHaveTextContent('Replaces: Standardise');
    await user.click(option(/^Scale from 0 to 1/));
    expect(brief()).toEqual(['standard_scaler(fare)', 'minmax_scaler(age)']);
    expect(onUndo).toHaveBeenCalledWith('Scale from 0 to 1 took the place of Standardise on age.');
  });

  it('"No changes" is a choice: it takes everything off the column', async () => {
    const user = setup([step('b', 'standard_scaler', ['age', 'fare'])]);
    await user.click(choose('age'));
    await user.click(option(/^No changes/));
    expect(brief()).toEqual(['standard_scaler(fare)']);
    expect(within(row('age')).getByText('No changes')).toBeInTheDocument();
  });

  it('several columns: the bar applies to all that fit and counts them', async () => {
    const user = setup();
    await user.click(screen.getByRole('button', { name: /^Numbers/ }));
    await user.click(screen.getByRole('checkbox', { name: 'Select the 3 columns shown' }));
    const bar = screen.getByRole('region', { name: 'Selected columns' });
    expect(bar).toHaveTextContent('3 columns selected');
    await user.click(within(bar).getByRole('button', { name: 'Choose for 3 columns' }));
    await user.click(option(/^Standardise/));
    expect(brief()).toEqual(['standard_scaler(age,fare,code)']);
    expect(onUndo).toHaveBeenCalledWith('Applied to 3 columns.');

    // Mixed types: each operation says how many it fits.
    await user.click(screen.getByRole('button', { name: /^All/ }));
    await user.click(screen.getByRole('checkbox', { name: 'Select city' }));
    await user.click(screen.getByRole('button', { name: 'Choose for 4 columns' }));
    expect(option(/^Scale from 0 to 1/)).toHaveTextContent('For 3 of 4 columns');
    await user.click(option(/^Fill missing: most common/));
    expect(brief()).toEqual(['standard_scaler(age,fare,code)', 'imputation(age,fare,city,code)']);

    await user.click(screen.getByRole('button', { name: 'Remove their transformations' }));
    expect(current).toEqual([]);
  });

  it('editing the settings of one column splits a shared step; the whole step stays one click away', async () => {
    const user = setup([step('w', 'winsorization', ['age', 'fare'], { limits: 0.05 })]);
    await user.click(screen.getByRole('button', { name: /Cap the extremes, step 1: change it for age/ }));
    const panel = screen.getByTestId('column-op-panel');
    expect(within(panel).getByRole('heading', { name: 'Cap the extremes on age' })).toHaveFocus();
    expect(panel).toHaveTextContent('1 other column uses the same step. What you change here only affects age.');
    const limits = within(panel).getByRole('spinbutton', { name: 'limits' });
    await user.clear(limits);
    // Not valid yet: nothing is applied, and it says so.
    expect(panel).toHaveTextContent('Not applied yet');
    expect(brief()).toEqual(['winsorization(age,fare)']);
    await user.type(limits, '0.2');
    expect(current).toEqual([
      step('w', 'winsorization', ['fare'], { limits: 0.05 }),
      { ...step(current[1]!.id, 'winsorization', ['age'], { limits: 0.2 }) },
    ]);
    // Still typing in the same field, in the same open row.
    expect(limits).toHaveFocus();
    await user.click(within(panel).getByRole('button', { name: 'Done' }));
    expect(screen.queryByTestId('column-op-panel')).toBeNull();
    expect(screen.getByRole('button', { name: /step 2: change it for age/ })).toHaveFocus();
  });

  it('keeps the "?" help of every setting, and previews only that column', async () => {
    const user = setup([step('w', 'winsorization', ['age', 'fare'], { limits: 0.05 })]);
    await user.click(screen.getByRole('button', { name: /Cap the extremes, step 1: change it for fare/ }));
    await user.hover(screen.getByRole('button', { name: 'About limits' }));
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Share to cap.');
    expect(await screen.findByText(/Tried on 100 sample rows/)).toBeInTheDocument();
    expect(onPreview).toHaveBeenCalledWith([step('w', 'winsorization', ['fare'], { limits: 0.05 })], 'w');
  });

  it('the operation itself can be changed from the chip', async () => {
    const user = setup([step('w', 'standard_scaler', ['age', 'fare'])]);
    await user.click(screen.getByRole('button', { name: /Standardise, step 1: change it for age/ }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Transformation' }), 'Fill missing: median');
    expect(brief()).toEqual(['standard_scaler(fare)', 'imputation(age)']);
    expect(current[1]!.params).toEqual({ strategy: 'median' });
    expect(onUndo).toHaveBeenCalledWith('Fill missing: median took the place of Standardise on age.');
  });

  it('removes an operation from one column, and moves it earlier / later', async () => {
    const user = setup([step('a', 'imputation', ['age'], { strategy: 'mean' }), step('b', 'standard_scaler', ['age'])]);
    await user.click(screen.getByRole('button', { name: /Standardise, step 2: change it for age/ }));
    expect(screen.getByRole('button', { name: 'Do it later' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Do it earlier' }));
    expect(current.map((s) => s.id)).toEqual(['b', 'a']);
    await user.click(screen.getByRole('button', { name: 'Remove Standardise from age' }));
    expect(current.map((s) => s.id)).toEqual(['a']);
    expect(onUndo).toHaveBeenCalledWith('Standardise removed from age.');
  });

  it('an operation that needs an answer opens right away (rename)', async () => {
    const user = setup();
    await user.click(choose('age'));
    await user.click(option(/^Rename/));
    const field = screen.getByRole('textbox', { name: 'New name' });
    await user.clear(field);
    await user.type(field, 'years');
    expect(current[0]!.params).toEqual({ mapping: { age: 'years' } });
    expect(screen.getByRole('button', { name: /Rename: years, step 1/ })).toBeInTheDocument();
  });

  it('a new name that another column has is said, not applied, and hurts nobody on the way', async () => {
    const user = setup([step('i', 'imputation', ['age'], { strategy: 'mean' })]);
    await user.click(choose('fare'));
    await user.click(option(/^Rename/));
    const field = screen.getByRole('textbox', { name: 'New name' });
    // Goes through "age", which exists.
    await user.clear(field);
    await user.type(field, 'age');
    expect(screen.getByTestId('column-op-panel')).toHaveTextContent('Another column is already called age.');
    await user.type(field, '2');
    expect(screen.getByTestId('column-op-panel')).not.toHaveTextContent('Another column');
    expect(current.map((s) => [s.type, s.columns])).toEqual([
      ['imputation', ['age']],
      ['rename_columns', ['fare']],
    ]);
    expect(current[1]!.params).toEqual({ mapping: { fare: 'age2' } });
  });

  it('search and type filter narrow the rows', async () => {
    const user = setup();
    await user.type(screen.getByRole('searchbox', { name: 'Find a column' }), 'cit');
    expect(screen.getByRole('button', { name: 'Choose a transformation for city' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Choose a transformation for age' })).toBeNull();
    await user.clear(screen.getByRole('searchbox', { name: 'Find a column' }));
    await user.type(screen.getByRole('searchbox', { name: 'Find a column' }), 'zzz');
    expect(screen.getByText('No column matches.')).toBeInTheDocument();
  });

  it('keyboard: open, move between options, Escape closes and gives the focus back', async () => {
    const user = setup();
    choose('age').focus();
    await user.keyboard('{Enter}');
    const options = within(picker()).getAllByRole('button').filter((b) => b.hasAttribute('data-op-option'));
    expect(options[0]).toHaveFocus();
    await user.keyboard('{ArrowDown}');
    expect(options[1]).toHaveFocus();
    await user.keyboard('{End}');
    expect(options[options.length - 1]).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(screen.queryByTestId('operation-picker')).toBeNull();
    expect(choose('age')).toHaveFocus();
  });

  describe('suggestions', () => {
    const RECS: StepRecommendation[] = [
      { rule: 'impute_numeric', step: step('r1', 'imputation', ['age'], { strategy: 'median' }), reasoning: 'age has gaps.' },
      { rule: 'one_hot_low_cardinality', step: step('r2', 'one_hot_encoding', ['city']), reasoning: 'few categories' },
    ];

    it('are said in the row, with the reason, and applied with one click', async () => {
      const user = setup([], RECS);
      const line = within(row('age')).getByTestId('row-suggestion');
      expect(line).toHaveTextContent('Suggested: Fill missing: median');
      expect(screen.queryByText(/impute_numeric/)).toBeNull();
      await user.hover(within(line).getByRole('button', { name: 'Why Fill missing: median is suggested' }));
      expect(await screen.findByRole('tooltip')).toHaveTextContent('age has gaps.');
      await user.click(within(line).getByRole('button', { name: 'Apply Fill missing: median to age' }));
      expect(current).toEqual([step('r1', 'imputation', ['age'], { strategy: 'median' })]);
      expect(within(row('age')).queryByTestId('row-suggestion')).toBeNull();
    });

    it('come first in the picker', async () => {
      const user = setup([], RECS);
      await user.click(choose('city'));
      const first = within(picker()).getByRole('group', { name: 'Recommended' });
      expect(within(first).getByRole('button', { name: /^One-hot/ })).toBeInTheDocument();
    });

    it('can be applied all at once, with undo', async () => {
      const user = setup([], RECS);
      await user.click(screen.getByRole('button', { name: 'Apply all 2 suggestions' }));
      expect(brief()).toEqual(['imputation(age)', 'one_hot_encoding(city)']);
      expect(onUndo).toHaveBeenCalledWith('Applied to 2 columns.');
      expect(screen.queryByRole('button', { name: /Apply all/ })).toBeNull();
    });
  });

  it('names the new columns once a preview has shown them', async () => {
    const user = setup([step('o', 'one_hot_encoding', ['city'])]);
    onPreview.mockResolvedValue({ ...PREVIEW, added_columns: ['city_a', 'city_b'], removed_columns: ['city'] });
    await user.click(screen.getByRole('button', { name: /One-hot, step 1: change it for city/ }));
    expect(await screen.findByText('Replaced by new columns: city_a, city_b')).toBeInTheDocument();
  });

  it('reads in Spanish', async () => {
    await act(() => setLanguage('es'));
    const user = setup([step('b', 'standard_scaler', ['age'])]);
    expect(screen.getByRole('heading', { name: 'Qué hacer con cada columna' })).toBeInTheDocument();
    expect(within(row('age')).getByText('Estandarizar')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Elegir una transformación para city' }));
    expect(option(/^Rellenar vacíos: más frecuente/)).toBeInTheDocument();
  });
});

describe('<StepList> and <StepEditor>', () => {
  it('any step opens with everything together; its operation can be redone', async () => {
    const user = setup([step('a', 'imputation', ['age'], { strategy: 'mean' }), step('b', 'standard_scaler', ['age', 'fare'])]);
    await user.click(screen.getByRole('button', { name: 'Step 2: Standardise. Open it' }));
    const editor = screen.getByTestId('step-editor');
    expect(within(editor).getByRole('heading', { level: 2, name: 'Standardise' })).toHaveFocus();
    expect(within(editor).getByText('Step 2 of 2')).toBeInTheDocument();
    for (const part of ['What this step does', 'Columns', 'Settings', 'Before and after']) {
      expect(within(editor).getByRole('heading', { name: part })).toBeInTheDocument();
    }
    expect(within(editor).getByRole('checkbox', { name: 'age' })).toBeChecked();
    await user.click(within(editor).getByRole('checkbox', { name: 'code' }));
    await user.selectOptions(within(editor).getByRole('combobox', { name: 'What this step does' }), 'Cap the extremes');
    expect(within(editor).getByRole('spinbutton', { name: 'limits' })).toHaveValue(0.05);
    // Nothing is in the pipeline until Save.
    expect(current[1]!.type).toBe('standard_scaler');
    await user.click(within(editor).getByRole('button', { name: 'Save step' }));
    expect(current[1]).toEqual(step('b', 'winsorization', ['age', 'fare', 'code'], { limits: 0.05 }));
  });

  it('leaves out, and names, the columns the new operation cannot use', async () => {
    const user = setup([step('a', 'imputation', ['age', 'city'], { strategy: 'most_frequent' })]);
    await user.click(screen.getByRole('button', { name: /Step 1/ }));
    const editor = screen.getByTestId('step-editor');
    await user.selectOptions(within(editor).getByRole('combobox', { name: 'What this step does' }), 'Standardise');
    expect(editor).toHaveTextContent('1 column was left out because this does not work on it: city.');
    await user.click(within(editor).getByRole('button', { name: /Show 2 columns it cannot use/ }));
    const city = within(editor).getByRole('checkbox', { name: /city/ });
    expect(city).toBeDisabled();
    expect(city).toHaveAccessibleDescription(/does not work on this type/i);
    expect(within(editor).getByRole('checkbox', { name: /^y/ })).toHaveAccessibleDescription(/models predict it/);
  });

  it('trying another operation and coming back loses no column', async () => {
    const user = setup([step('a', 'imputation', ['age', 'city'], { strategy: 'most_frequent' })]);
    await user.click(screen.getByRole('button', { name: /Step 1/ }));
    const editor = screen.getByTestId('step-editor');
    const operation = within(editor).getByRole('combobox', { name: 'What this step does' });
    await user.selectOptions(operation, 'Fill missing: median');
    expect(editor).toHaveTextContent('left out because this does not work on it: city');
    // Ticking something else does not forget it.
    await user.click(within(editor).getByRole('checkbox', { name: 'fare' }));
    await user.selectOptions(operation, 'Fill missing: most common');
    expect(editor).not.toHaveTextContent('left out');
    await user.click(within(editor).getByRole('button', { name: 'Save step' }));
    expect([...current[0]!.columns].sort()).toEqual(['age', 'city', 'fare']);
  });

  it('arrows on the closed operation list open it instead of changing the step', async () => {
    const user = setup([step('a', 'standard_scaler', ['age'])]);
    await user.click(screen.getByRole('button', { name: /Standardise, step 1: change it for age/ }));
    const select = screen.getByRole('combobox', { name: 'Transformation' }) as HTMLSelectElement;
    const showPicker = vi.fn();
    Object.defineProperty(select, 'showPicker', { value: showPicker });
    select.focus();
    await user.keyboard('{ArrowDown}');
    expect(showPicker).toHaveBeenCalled();
    expect(brief()).toEqual(['standard_scaler(age)']);
  });

  it('Save is off, with the reason in words, while the step cannot run', async () => {
    const user = setup([step('a', 'standard_scaler', ['age'])]);
    await user.click(screen.getByRole('button', { name: /Step 1/ }));
    await user.click(screen.getByRole('button', { name: 'Select none' }));
    const save = screen.getByRole('button', { name: 'Save step' });
    expect(save).toBeDisabled();
    expect(save).toHaveAccessibleDescription('Choose at least one column.');
  });

  it('Save is off when the server would reject the step', async () => {
    const user = setup([step('a', 'standard_scaler', ['age'])]);
    onPreview.mockResolvedValue({ ...PREVIEW, status: 'invalid', error: { step_id: 'a', message: 'not a number' } });
    await user.click(screen.getByRole('button', { name: /Step 1/ }));
    expect(await screen.findByText('not a number')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save step' })).toBeDisabled());
  });

  it('explains an older server (404) and still lets the step be saved', async () => {
    const user = setup([step('a', 'standard_scaler', ['age'])]);
    onPreview.mockRejectedValue(Object.assign(new Error('nope'), { response: { status: 404 } }));
    await user.click(screen.getByRole('button', { name: /Step 1/ }));
    expect(await screen.findByText(/does not offer previews yet/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save step' })).toBeEnabled();
  });

  it('Alt + arrows reorder and keep the focus; arrows move between steps', async () => {
    const user = setup([step('a', 'imputation', ['age'], { strategy: 'mean' }), step('b', 'standard_scaler', ['fare'])]);
    screen.getByRole('button', { name: /^Step 2: Standardise/ }).focus();
    await user.keyboard('{Alt>}{ArrowUp}{/Alt}');
    expect(current.map((s) => s.id)).toEqual(['b', 'a']);
    expect(screen.getByRole('button', { name: /^Step 1: Standardise/ })).toHaveFocus();
    await user.keyboard('{ArrowDown}');
    expect(screen.getByRole('button', { name: /^Step 2: Fill missing/ })).toHaveFocus();
  });

  it('a step with a problem offers to delete it or choose its columns, right in the list', async () => {
    const user = setup([step('a', 'standard_scaler', []), step('b', 'standard_scaler', ['fare'])]);
    const list = screen.getByTestId('step-list');
    expect(list).toHaveTextContent('Choose at least one column.');
    expect(within(list).getAllByRole('button', { name: 'Delete this step' })).toHaveLength(1);
    await user.click(within(list).getByRole('button', { name: 'Choose columns' }));
    expect(screen.getByTestId('step-editor')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Back to all columns' }));
    await user.click(within(screen.getByTestId('step-list')).getByRole('button', { name: 'Delete this step' }));
    expect(brief()).toEqual(['standard_scaler(fare)']);
    expect(screen.queryByRole('button', { name: 'Delete this step' })).toBeNull();
  });

  it('a column the dataset does not have can be unticked', async () => {
    const user = setup([step('a', 'standard_scaler', ['age', 'ghost'])]);
    await user.click(screen.getByRole('button', { name: /Step 1/ }));
    const editor = screen.getByTestId('step-editor');
    const ghost = within(editor).getByRole('checkbox', { name: /ghost/ });
    expect(ghost).toBeChecked();
    expect(ghost).toHaveAccessibleDescription(/not in the dataset/);
    await user.click(ghost);
    expect(within(editor).queryByRole('checkbox', { name: /ghost/ })).toBeNull();
    await user.click(within(editor).getByRole('button', { name: 'Save step' }));
    expect(brief()).toEqual(['standard_scaler(age)']);
  });

  it('forgets the columns it was holding back when the step changes underneath', async () => {
    const props = {
      steps: [step('a', 'imputation', ['age', 'city'], { strategy: 'most_frequent' })],
      catalog: CARDS,
      catalogById: BY_ID,
      profileColumns: COLUMNS,
      ctx: CTX,
      onPreview,
      onSave: vi.fn(),
      onCancel: vi.fn(),
      onBack: vi.fn(),
      onRemove: vi.fn(),
    };
    const first = step('a', 'imputation', ['age', 'city'], { strategy: 'most_frequent' });
    const second = step('a', 'standard_scaler', ['age']);
    function Editor({ s }: { s: PipelineSpecStep }) {
      const text = useOpText(BY_ID);
      const [d, setD] = useState(s);
      return <StepEditor {...props} step={s} draft={d} text={text} problem={null} onDraft={setD} />;
    }
    onPreview.mockResolvedValue(PREVIEW);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const view = render(
      <QueryClientProvider client={qc}>
        <Editor s={first} />
      </QueryClientProvider>,
    );
    const user = userEvent.setup();
    await user.selectOptions(screen.getByRole('combobox', { name: 'What this step does' }), 'Standardise');
    expect(screen.getByTestId('step-editor')).toHaveTextContent('left out');
    // Undo (or the board) turns the step into another one: the old wish is not kept.
    view.rerender(
      <QueryClientProvider client={qc}>
        <Editor s={second} />
      </QueryClientProvider>,
    );
    expect(screen.getByTestId('step-editor')).not.toHaveTextContent('left out');
  });

  it('explains itself when there are no steps', () => {
    setup();
    expect(screen.getByTestId('step-list')).toHaveTextContent('No steps yet');
  });
});
