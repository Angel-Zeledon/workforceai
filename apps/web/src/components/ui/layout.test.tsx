import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { PageHeader } from './PageHeader';
import { Tabs } from './Tabs';
import { Pagination } from './Pagination';
import { paginate } from './paginate';

describe('<PageHeader>', () => {
  it('renders title, subtitle, breadcrumb and actions', () => {
    render(
      <PageHeader
        title="Deployments"
        subtitle="Models serving traffic"
        breadcrumb={<span>Workspace</span>}
        actions={<button type="button">New</button>}
      />,
    );
    expect(screen.getByRole('heading', { level: 1, name: 'Deployments' })).toBeInTheDocument();
    expect(screen.getByText('Models serving traffic')).toBeInTheDocument();
    expect(screen.getByText('Workspace')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New' })).toBeInTheDocument();
  });
});

describe('<Tabs>', () => {
  const tabs = [
    { value: 'a', label: 'Alpha' },
    { value: 'b', label: 'Beta', badge: 3 },
    { value: 'c', label: 'Gamma', disabled: true },
  ];

  it('exposes tablist semantics and switches with arrow keys', () => {
    const onChange = vi.fn();
    render(
      <Tabs tabs={tabs} value="a" onChange={onChange} aria-label="Sections">
        <p>panel a</p>
      </Tabs>,
    );
    expect(screen.getByRole('tablist', { name: 'Sections' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Alpha' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('panel a');
    fireEvent.keyDown(screen.getByRole('tab', { name: 'Alpha' }), { key: 'ArrowRight' });
    expect(onChange).toHaveBeenCalledWith('b');
    fireEvent.click(screen.getByRole('tab', { name: /Beta/ }));
    expect(onChange).toHaveBeenLastCalledWith('b');
    expect(screen.getByRole('tab', { name: 'Gamma' })).toBeDisabled();
  });
});

describe('<Pagination>', () => {
  it('paginates and shows the count', () => {
    const items = Array.from({ length: 45 }, (_, i) => i);
    expect(paginate(items, 2)).toHaveLength(5);
    const onPage = vi.fn();
    render(<Pagination page={0} total={45} onPage={onPage} />);
    expect(screen.getByText('1-20 of 45')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Previous page' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
    expect(onPage).toHaveBeenCalledWith(1);
  });

  it('renders nothing for a single page', () => {
    const { container } = render(<Pagination page={0} total={10} onPage={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('clampPage', () => {
  it('clamps into range when a list shrinks', async () => {
    const { clampPage } = await import('./paginate');
    expect(clampPage(3, 45)).toBe(2);
    expect(clampPage(5, 0)).toBe(0);
    expect(clampPage(-1, 45)).toBe(0);
    expect(clampPage(1, 45)).toBe(1);
  });
});
