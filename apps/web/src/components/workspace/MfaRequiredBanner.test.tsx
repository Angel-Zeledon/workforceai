import { afterEach, describe, expect, it } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { noteMfaRequired, useMfaNotice } from '@/state/mfaNotice';
import { MfaRequiredBanner } from './MfaRequiredBanner';

const refusal = (code: string, enrolled = false, status = 403) => ({
  response: { status, data: { detail: 'x', code, params: { enrolled } } },
});

function mount() {
  return render(
    <MemoryRouter>
      <MfaRequiredBanner />
    </MemoryRouter>,
  );
}

afterEach(() => useMfaNotice.getState().dismiss());

describe('two-step verification required banner', () => {
  it('stays hidden until the API refuses with workspace_requires_mfa', () => {
    mount();
    expect(screen.queryByRole('alert')).toBeNull();
    act(() => noteMfaRequired(refusal('role_lacks_permission')));
    act(() => noteMfaRequired(refusal('workspace_requires_mfa', false, 401)));
    expect(screen.queryByRole('alert')).toBeNull();
    act(() => noteMfaRequired(refusal('workspace_requires_mfa')));
    expect(screen.getByRole('alert')).toHaveTextContent('This workspace requires two-step verification.');
    expect(screen.getByRole('link', { name: 'Set it up now' })).toHaveAttribute('href', '/account?tab=security');
  });

  it('asks to sign in again when a factor is already enrolled', () => {
    mount();
    act(() => noteMfaRequired(refusal('workspace_requires_mfa', true)));
    expect(screen.getByRole('alert')).toHaveTextContent(/sign in again/);
    expect(screen.queryByRole('link')).toBeNull();
  });

  it('names the installation policy and can be dismissed', async () => {
    mount();
    act(() => noteMfaRequired(refusal('installation_requires_mfa')));
    expect(screen.getByRole('alert')).toHaveTextContent('This installation requires two-step verification.');
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByRole('alert')).toBeNull();
  });
});
