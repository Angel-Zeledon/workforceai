import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { AdvancedSection } from './AdvancedSection';
import { EmptyState } from './EmptyState';
import { Database } from 'lucide-react';

describe('<AdvancedSection>', () => {
  beforeEach(() => window.localStorage.clear());

  it('is collapsed by default and toggles with the keyboard', async () => {
    const user = userEvent.setup();
    render(
      <AdvancedSection formId="t1">
        <input aria-label="Rare option" />
      </AdvancedSection>,
    );
    const btn = screen.getByRole('button', { name: /Advanced options/ });
    expect(btn).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByLabelText('Rare option')).not.toBeVisible();
    btn.focus();
    await user.keyboard('{Enter}');
    expect(btn).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByLabelText('Rare option')).toBeVisible();
    await user.keyboard(' ');
    expect(btn).toHaveAttribute('aria-expanded', 'false');
  });

  it('remembers the open state per form', async () => {
    const user = userEvent.setup();
    const { unmount } = render(
      <AdvancedSection formId="remember">
        <p>body</p>
      </AdvancedSection>,
    );
    await user.click(screen.getByRole('button'));
    unmount();
    render(
      <AdvancedSection formId="remember">
        <p>body</p>
      </AdvancedSection>,
    );
    expect(screen.getByRole('button')).toHaveAttribute('aria-expanded', 'true');
    render(
      <AdvancedSection formId="other" title="Other">
        <p>x</p>
      </AdvancedSection>,
    );
    expect(screen.getByRole('button', { name: 'Other' })).toHaveAttribute('aria-expanded', 'false');
  });

  it('still works when localStorage throws', async () => {
    const user = userEvent.setup();
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    render(
      <AdvancedSection formId="boom">
        <p>body</p>
      </AdvancedSection>,
    );
    await user.click(screen.getByRole('button'));
    expect(screen.getByRole('button')).toHaveAttribute('aria-expanded', 'true');
    vi.restoreAllMocks();
  });
});

describe('<EmptyState nextStep>', () => {
  it('renders the next step as a link', () => {
    render(
      <MemoryRouter>
        <EmptyState
          icon={Database}
          title="No data"
          description="d"
          nextStep={{ label: 'Build a pipeline', to: '/p' }}
        />
      </MemoryRouter>,
    );
    expect(screen.getByRole('link', { name: /Build a pipeline/ })).toHaveAttribute('href', '/p');
    expect(screen.getByTestId('empty-state-next-step')).toHaveTextContent('Next step:');
  });
});
