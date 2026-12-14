import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useAuthStore } from '@/state/auth';
vi.mock('@/api/endpoints', () => ({ describeApi: { models: vi.fn().mockResolvedValue([]) } }));

import { EventLogDrawer } from './EventLogDrawer';

class FakeWebSocket {
  onopen = null;
  onmessage = null;
  onclose = null;
  onerror = null;
  close() {}
}

function Harness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Open log
      </button>
      {/* Re-created on every render: must not re-run the focus effect. */}
      <EventLogDrawer runId="r1" open={open} onClose={() => setOpen(false)} />
    </>
  );
}

describe('EventLogDrawer focus management', () => {
  const realWS = globalThis.WebSocket;
  beforeEach(() => {
    // @ts-expect-error test double
    globalThis.WebSocket = FakeWebSocket;
    useAuthStore.setState({ accessToken: 'tok', refreshToken: null, user: null });
  });
  afterEach(() => {
    globalThis.WebSocket = realWS;
    vi.restoreAllMocks();
  });

  it('moves focus in, traps Tab, closes on Escape and restores focus', async () => {
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Harness />
      </QueryClientProvider>,
    );
    const opener = screen.getByRole('button', { name: 'Open log' });
    await user.click(opener);

    const dialog = screen.getByRole('dialog');
    expect(dialog).toContainElement(document.activeElement as HTMLElement);
    const first = document.activeElement as HTMLElement;

    // Shift+Tab from the first control wraps to the last one, still inside.
    await user.tab({ shift: true });
    expect(dialog).toContainElement(document.activeElement as HTMLElement);
    expect(document.activeElement).not.toBe(first);
    // Tab from the last control wraps back to the first.
    await user.tab();
    expect(document.activeElement).toBe(first);

    // Many Tabs never leave the dialog.
    for (let i = 0; i < 10; i++) await user.tab();
    expect(dialog).toContainElement(document.activeElement as HTMLElement);

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });
});
