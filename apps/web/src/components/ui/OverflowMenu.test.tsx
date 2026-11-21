import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { OverflowMenu, type MenuEntry } from './OverflowMenu';

function setup(items: MenuEntry[], label?: string) {
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route path="/" element={<OverflowMenu items={items} label={label} />} />
        <Route path="/card" element={<p>card page</p>} />
      </Routes>
    </MemoryRouter>,
  );
  return user;
}

const trigger = () => screen.getByRole('button', { name: 'More actions' });

describe('<OverflowMenu>', () => {
  it('is an icon button named "More actions" that toggles a menu', async () => {
    const user = setup([{ label: 'Download', onSelect: () => {} }]);
    expect(trigger()).toHaveAttribute('aria-haspopup', 'menu');
    expect(trigger()).toHaveAttribute('aria-expanded', 'false');
    await user.click(trigger());
    expect(trigger()).toHaveAttribute('aria-expanded', 'true');
    const menu = screen.getByRole('menu');
    expect(trigger()).toHaveAttribute('aria-controls', menu.id);
    expect(screen.getByRole('menuitem', { name: 'Download' })).toHaveFocus();
    await user.click(trigger());
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('renders nothing without actions', () => {
    setup([{ type: 'separator' }]);
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('supports the keyboard: arrows, Home/End, typeahead, Escape returns focus', async () => {
    const select = vi.fn();
    const user = setup([
      { label: 'Register', onSelect: select },
      { label: 'Disabled one', disabled: true },
      { label: 'Download', onSelect: () => {} },
      { label: 'Model card', onSelect: () => {} },
    ]);
    trigger().focus();
    await user.keyboard('{ArrowUp}');
    expect(screen.getByRole('menuitem', { name: 'Model card' })).toHaveFocus();
    await user.keyboard('{ArrowDown}');
    expect(screen.getByRole('menuitem', { name: 'Register' })).toHaveFocus();
    await user.keyboard('{ArrowDown}');
    // Disabled items are skipped.
    expect(screen.getByRole('menuitem', { name: 'Download' })).toHaveFocus();
    await user.keyboard('{Home}');
    expect(screen.getByRole('menuitem', { name: 'Register' })).toHaveFocus();
    await user.keyboard('{End}');
    expect(screen.getByRole('menuitem', { name: 'Model card' })).toHaveFocus();
    await user.keyboard('d');
    expect(screen.getByRole('menuitem', { name: 'Download' })).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(trigger()).toHaveFocus();

    await user.keyboard('{Enter}');
    expect(screen.getByRole('menuitem', { name: 'Register' })).toHaveFocus();
    await user.keyboard('{Enter}');
    expect(select).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(trigger()).toHaveFocus();
  });

  it('marks disabled items and ignores clicks on them', async () => {
    const select = vi.fn();
    const user = setup([{ label: 'Cancel run', disabled: true, onSelect: select }]);
    await user.click(trigger());
    const item = screen.getByRole('menuitem', { name: 'Cancel run' });
    expect(item).toHaveAttribute('aria-disabled', 'true');
    await user.click(item);
    expect(select).not.toHaveBeenCalled();
  });

  it('closes on an outside click and on Tab', async () => {
    const user = setup([{ label: 'Download', onSelect: () => {} }]);
    await user.click(trigger());
    await user.click(document.body);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    await user.click(trigger());
    await user.keyboard('{Tab}');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('puts destructive items last, after a separator, and groups headings', async () => {
    const user = setup([
      { label: 'Delete', destructive: true, onSelect: () => {} },
      { type: 'heading', label: 'Tools' },
      { label: 'Notebooks', to: '/card' },
      { type: 'separator' },
      { label: 'Download', onSelect: () => {} },
    ]);
    await user.click(trigger());
    const items = screen.getAllByRole('menuitem').map((el) => el.textContent);
    expect(items).toEqual(['Notebooks', 'Download', 'Delete']);
    expect(screen.getAllByRole('separator')).toHaveLength(2);
    expect(within(screen.getByRole('group', { name: 'Tools' })).getByRole('menuitem')).toHaveTextContent(
      'Notebooks',
    );
  });

  it('link items navigate', async () => {
    const user = setup([{ label: 'Model card', to: '/card' }]);
    await user.click(trigger());
    await user.click(screen.getByRole('menuitem', { name: 'Model card' }));
    expect(screen.getByText('card page')).toBeInTheDocument();
  });

  it('asks before running an item with confirm', async () => {
    const remove = vi.fn();
    const user = setup([
      {
        label: 'Delete',
        destructive: true,
        onSelect: remove,
        confirm: { title: 'Delete endpoint?', body: 'Traffic stops.', confirmLabel: 'Delete endpoint' },
      },
    ]);
    await user.click(trigger());
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }));
    const dialog = screen.getByRole('dialog', { name: 'Delete endpoint?' });
    expect(remove).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(remove).not.toHaveBeenCalled();
    await user.click(trigger());
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }));
    await user.click(screen.getByRole('button', { name: 'Delete endpoint' }));
    expect(remove).toHaveBeenCalledTimes(1);
  });

  it('a labelled trigger is a menu button with its text', async () => {
    const user = setup([{ label: 'Quick train wizard', to: '/card' }], 'New');
    const btn = screen.getByRole('button', { name: 'New' });
    await user.click(btn);
    expect(screen.getByRole('menu')).toHaveAccessibleName('New');
  });
});
