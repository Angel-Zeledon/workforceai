import { render, screen } from '@testing-library/react';
import { lazy, Suspense } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { AppErrorBoundary } from '@/components/AppErrorBoundary';

describe('AppErrorBoundary and lazy chunks', () => {
  it('shows the new-version message with a reload button when a chunk fails to load', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const Broken = lazy(() =>
      Promise.reject(new TypeError('Failed to fetch dynamically imported module: /assets/x.js')),
    );
    render(
      <AppErrorBoundary resetKey="/x">
        <Suspense fallback={<p>loading</p>}>
          <Broken />
        </Suspense>
      </AppErrorBoundary>,
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(/new version/i);
    expect(screen.getByRole('button', { name: /reload/i })).toBeInTheDocument();
  });
});
