import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { MaturityBadge } from '@/components/ConnectionForm';

describe('MaturityBadge', () => {
  it('labels experimental connectors', () => {
    render(<MaturityBadge maturity="experimental" />);
    expect(screen.getByText('Experimental')).toBeTruthy();
  });

  it('labels beta connectors', () => {
    render(<MaturityBadge maturity="beta" />);
    expect(screen.getByText('Beta')).toBeTruthy();
  });

  it('renders nothing for stable or unknown connectors', () => {
    const { container, rerender } = render(<MaturityBadge maturity="stable" />);
    expect(container.textContent).toBe('');
    rerender(<MaturityBadge />);
    expect(container.textContent).toBe('');
  });
});
