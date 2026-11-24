import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { RecipeSwitcher, type RecipeSwitcherProps } from './RecipeSwitcher';

const VARIANTS = [
  { id: 'robust', name: 'Robust scaling', steps: [] },
  { id: 'plain', name: 'Plain', steps: [] },
];

function setup(over: Partial<RecipeSwitcherProps> = {}) {
  const props: RecipeSwitcherProps = {
    variants: VARIANTS,
    activeId: null,
    onSelect: vi.fn(),
    onNew: vi.fn(),
    onRename: vi.fn(),
    onDelete: vi.fn(),
    usesOf: () => 0,
    ...over,
  };
  render(<RecipeSwitcher {...props} />);
  return props;
}

describe('<RecipeSwitcher>', () => {
  it('lists the base and every variant and marks the chosen one', async () => {
    const props = setup({ activeId: 'plain' });
    const group = screen.getByRole('group', { name: 'Recipe to edit' });
    expect(within(group).getByRole('button', { name: 'Base (all algorithms)' })).toHaveAttribute('aria-pressed', 'false');
    expect(within(group).getByRole('button', { name: 'Plain' })).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(within(group).getByRole('button', { name: 'Robust scaling' }));
    expect(props.onSelect).toHaveBeenCalledWith('robust');
  });

  it('says clearly that a variant is being edited and the base is not', () => {
    setup({ activeId: 'robust' });
    expect(screen.getByTestId('recipe-banner')).toHaveTextContent(
      'You are editing the variant "Robust scaling"; the base is unchanged.',
    );
  });

  it('shows no banner for the base', () => {
    setup();
    expect(screen.queryByTestId('recipe-banner')).not.toBeInTheDocument();
  });

  it('creates a variant with a name and refuses a name already used', async () => {
    const user = userEvent.setup();
    const props = setup();
    await user.click(screen.getByRole('button', { name: 'New variant' }));
    const dialog = screen.getByRole('dialog');
    const input = within(dialog).getByLabelText('Name');
    expect(input).toHaveValue('Variant 3');
    await user.clear(input);
    await user.type(input, 'plain');
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Another variant already has this name.');
    expect(within(dialog).getByRole('button', { name: 'Create variant' })).toBeDisabled();
    await user.clear(input);
    await user.type(input, 'Mine');
    await user.click(within(dialog).getByRole('button', { name: 'Create variant' }));
    expect(props.onNew).toHaveBeenCalledWith('Mine');
  });

  it('renames the chosen variant', async () => {
    const user = userEvent.setup();
    const props = setup({ activeId: 'plain' });
    await user.click(screen.getByRole('button', { name: 'Rename' }));
    const dialog = screen.getByRole('dialog');
    const input = within(dialog).getByLabelText('Name');
    expect(input).toHaveValue('Plain');
    await user.clear(input);
    await user.type(input, 'Simple');
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));
    expect(props.onRename).toHaveBeenCalledWith('plain', 'Simple');
  });

  it('asks before deleting, and says what happens to the models using it', async () => {
    const user = userEvent.setup();
    const props = setup({ activeId: 'plain', usesOf: () => 2 });
    await user.click(screen.getByRole('button', { name: 'Delete' }));
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('2 models that used it go back to the base steps.');
    expect(props.onDelete).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }));
    expect(props.onDelete).toHaveBeenCalledWith('plain');
  });

  it('viewers can look at variants but not change them', () => {
    setup({ activeId: 'plain', readOnly: true });
    expect(screen.queryByRole('button', { name: 'New variant' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Rename' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Robust scaling' })).toBeEnabled();
  });

  it('cannot switch while a transformation is unfinished, and says why', () => {
    setup({ lockedReason: 'Finish it first.' });
    expect(screen.getByRole('button', { name: 'Plain' })).toBeDisabled();
    expect(screen.getByRole('status')).toHaveTextContent('Finish it first.');
  });
});
