import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useConfirmAction } from '@/components/useConfirmAction';
import { ErrorBanner } from './ErrorBanner';
import { FormSection } from './FormSection';

function httpError(status: number, detail = 'boom') {
  return Object.assign(new Error('x'), {
    isAxiosError: true,
    response: { status, data: { detail }, headers: {} },
  });
}

describe('<ErrorBanner>', () => {
  it('shows the sentence and a way to fix it for a permission error', () => {
    render(<ErrorBanner error={httpError(403)} />);
    expect(screen.getByRole('alert')).toHaveTextContent('You do not have permission to do that.');
    expect(screen.getByRole('alert')).toHaveTextContent('Ask a workspace admin');
  });

  it('adds no fix line when the sentence already says what to do', () => {
    render(<ErrorBanner error={httpError(429)} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Wait a moment and try again.');
    expect(screen.getByRole('alert').querySelectorAll('p')).toHaveLength(1);
  });

  it('retries from the card variant', async () => {
    const onRetry = vi.fn();
    render(<ErrorBanner variant="card" error={httpError(500)} onRetry={onRetry} title="Could not load runs" />);
    expect(screen.getByText('Could not load runs')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(onRetry).toHaveBeenCalled();
  });
});

describe('<FormSection>', () => {
  it('shows title and description', () => {
    render(
      <FormSection title="Schedule" description="When it runs">
        <input aria-label="Cron" />
      </FormSection>,
    );
    expect(screen.getByRole('heading', { name: 'Schedule' })).toBeInTheDocument();
    expect(screen.getByText('When it runs')).toBeInTheDocument();
  });

  it('hides an advanced group until opened', async () => {
    window.localStorage.clear();
    render(
      <FormSection title="Retries" advancedId="uiReview-test">
        <input aria-label="Max attempts" />
      </FormSection>,
    );
    expect(screen.getByLabelText('Max attempts')).not.toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: /Retries/ }));
    expect(screen.getByLabelText('Max attempts')).toBeVisible();
  });
});

function Harness({ onDelete }: { onDelete: () => void }) {
  const { ask, dialog } = useConfirmAction();
  return (
    <>
      <button type="button" onClick={() => ask({ kind: 'revoke', name: 'key-1', onConfirm: onDelete })}>
        go
      </button>
      {dialog}
    </>
  );
}

describe('useConfirmAction', () => {
  it('asks first and only then runs the action', async () => {
    const onDelete = vi.fn();
    render(<Harness onDelete={onDelete} />);
    await userEvent.click(screen.getByRole('button', { name: 'go' }));
    expect(onDelete).not.toHaveBeenCalled();
    expect(screen.getByText('Revoke key-1?')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Revoke' }));
    expect(onDelete).toHaveBeenCalledTimes(1);
  });

  it('does nothing on cancel', async () => {
    const onDelete = vi.fn();
    render(<Harness onDelete={onDelete} />);
    await userEvent.click(screen.getByRole('button', { name: 'go' }));
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onDelete).not.toHaveBeenCalled();
  });
});
