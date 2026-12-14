import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { act } from 'react';
import { PwaPrompts } from '@/pwa/PwaPrompts';
import { usePwaStore, type BeforeInstallPromptEvent } from '@/pwa/pwaStore';
import { useAuthStore } from '@/state/auth';

describe('PwaPrompts', () => {
  beforeEach(() => {
    localStorage.clear();
    usePwaStore.setState({ waiting: null, installEvent: null, installed: false });
    useAuthStore.setState({ user: null });
  });

  it('renders nothing when there is nothing to say', () => {
    const { container } = render(<PwaPrompts />);
    expect(container).toBeEmptyDOMElement();
  });

  it('offers a reload when a new version is waiting', async () => {
    const postMessage = vi.fn();
    render(<PwaPrompts />);
    act(() => usePwaStore.getState().setWaiting({ postMessage } as unknown as ServiceWorker));
    expect(screen.getByText('New version available')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Reload' }));
    expect(postMessage).toHaveBeenCalledWith({ type: 'SKIP_WAITING' });
  });

  it('can be put off with Later', async () => {
    render(<PwaPrompts />);
    act(() => usePwaStore.getState().setWaiting({ postMessage: vi.fn() } as unknown as ServiceWorker));
    await userEvent.click(screen.getByRole('button', { name: 'Later' }));
    expect(screen.queryByText('New version available')).not.toBeInTheDocument();
  });

  it('shows the install prompt only to signed-in people', async () => {
    const ev = {
      prompt: vi.fn().mockResolvedValue(undefined),
      userChoice: Promise.resolve({ outcome: 'accepted' as const }),
    } as unknown as BeforeInstallPromptEvent;
    render(<PwaPrompts />);
    act(() => usePwaStore.getState().setInstallEvent(ev));
    expect(screen.queryByText('Install mymlflow')).not.toBeInTheDocument();
    act(() => useAuthStore.setState({ user: { id: 'u1' } as never }));
    expect(screen.getByText('Install mymlflow')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Install' }));
    expect(ev.prompt).toHaveBeenCalled();
  });

  it('remembers "Not now"', async () => {
    useAuthStore.setState({ user: { id: 'u1' } as never });
    render(<PwaPrompts />);
    act(() =>
      usePwaStore.getState().setInstallEvent({ prompt: vi.fn(), userChoice: new Promise(() => {}) } as unknown as BeforeInstallPromptEvent),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Not now' }));
    expect(screen.queryByText('Install mymlflow')).not.toBeInTheDocument();
    expect(localStorage.getItem('pycaret.pwa.installSnoozedUntil')).not.toBeNull();
  });
});
