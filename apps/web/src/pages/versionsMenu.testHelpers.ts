/** Test helpers for the editor's "Versions" menu (it replaced the version select and the Save version button). */
import { expect } from 'vitest';
import { screen, within } from '@testing-library/react';
import type { UserEvent } from '@testing-library/user-event';

export async function openVersionsMenu(user: UserEvent) {
  await user.click(await screen.findByRole('button', { name: /^Versions/ }));
}

/** Saves a version on purpose: menu, "Save as version…", dialog. */
export async function saveVersion(user: UserEvent, message?: string) {
  await openVersionsMenu(user);
  await user.click(await screen.findByRole('menuitem', { name: /^Save as version/ }));
  const dialog = await screen.findByRole('dialog', { name: 'Save as version' });
  if (message) await user.type(within(dialog).getByLabelText('Message (optional)'), message);
  await user.click(within(dialog).getByRole('button', { name: /^Save as v\d+$/ }));
}

/** Opens another version from the menu. */
export async function pickVersion(user: UserEvent, name: RegExp) {
  await openVersionsMenu(user);
  await user.click(await screen.findByRole('menuitem', { name }));
}

/** The labels of the versions the menu lists. */
export async function listedVersions(user: UserEvent): Promise<string[]> {
  await openVersionsMenu(user);
  const items = (await screen.findAllByRole('menuitem')).map((i) => i.textContent ?? '');
  await user.keyboard('{Escape}');
  return items;
}

/** The "Save as version…" entry is disabled when there is nothing new to save. */
export async function expectSaveVersionDisabled(user: UserEvent) {
  await openVersionsMenu(user);
  expect(await screen.findByRole('menuitem', { name: /^Save as version/ })).toHaveAttribute('aria-disabled', 'true');
  await user.keyboard('{Escape}');
}

/** The save-state label when edits are outside any version (null when "All changes saved"). */
export function unsavedState(): HTMLElement | null {
  const el = screen.queryByTestId('save-status');
  return el && el.getAttribute('data-phase') !== 'version' ? el : null;
}

export async function compareVersions(user: UserEvent) {
  await openVersionsMenu(user);
  await user.click(await screen.findByRole('menuitem', { name: 'Compare versions' }));
}

export async function restoreThisVersion(user: UserEvent) {
  await openVersionsMenu(user);
  await user.click(await screen.findByRole('menuitem', { name: 'Restore this version' }));
}
