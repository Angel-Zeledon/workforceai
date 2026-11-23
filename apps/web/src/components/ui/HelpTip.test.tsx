import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { en, es } from '@/i18n/resources';
import { HelpTip, WithHelp } from './HelpTip';

type Entry = { title?: unknown; body?: unknown; example?: unknown };

describe('HelpTip', () => {
  it('shows the definition on hover and hides it on Escape', async () => {
    const user = userEvent.setup();
    render(<WithHelp id="terms.psi">PSI</WithHelp>);
    const trigger = screen.getByRole('button', { name: /about psi/i });
    await user.hover(trigger);
    expect(await screen.findByRole('tooltip')).toHaveTextContent(/trained on/i);
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('opens on keyboard focus', async () => {
    render(<HelpTip id="terms.psi" />);
    await userEvent.tab();
    expect(await screen.findByRole('tooltip')).toBeInTheDocument();
  });

  it.each(['en', 'es'] as const)('every %s entry has a short title and body', (lang) => {
    const catalogue = { en, es }[lang].help as Record<string, Record<string, Entry>>;
    for (const [area, entries] of Object.entries(catalogue)) {
      for (const [key, e] of Object.entries(entries)) {
        const at = `${lang} help/${area}.${key}`;
        expect(typeof e.title === 'string' && e.title.length > 0, at).toBe(true);
        expect(typeof e.body === 'string' && e.body.length > 0, at).toBe(true);
        expect(String(e.body).length, `${at} body is at most 320 characters`).toBeLessThanOrEqual(320);
        expect(Object.keys(e).every((k) => ['title', 'body', 'example'].includes(k)), at).toBe(true);
      }
    }
  });
});
