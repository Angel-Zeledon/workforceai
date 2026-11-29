import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Tabs } from './Tabs';

const tabs = [
  { value: 'a', label: 'One' },
  { value: 'b', label: 'Two' },
];

describe('Tabs overflow', () => {
  afterEach(() => vi.restoreAllMocks());

  it('shows no fade when every tab fits', () => {
    render(<Tabs tabs={tabs} value="a" onChange={() => {}} />);
    expect(screen.queryByTestId('tabs-fade-right')).toBeNull();
    expect(screen.queryByTestId('tabs-fade-left')).toBeNull();
  });

  it('fades the cut edge when the tabs overflow', () => {
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(600);
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(300);
    render(<Tabs tabs={tabs} value="a" onChange={() => {}} />);
    expect(screen.getByTestId('tabs-fade-right')).toBeInTheDocument();
    expect(screen.queryByTestId('tabs-fade-left')).toBeNull();
  });
});
