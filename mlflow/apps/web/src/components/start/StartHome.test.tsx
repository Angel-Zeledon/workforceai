import { beforeEach, describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { useAuthStore } from '@/state/auth';
import { StartHome } from './StartHome';
import { writeStartProgress } from './startProgress';

const mount = (empty: boolean) =>
  render(
    <MemoryRouter>
      <StartHome wsId="w1" empty={empty} />
    </MemoryRouter>,
  );

beforeEach(() => {
  localStorage.clear();
  useAuthStore.setState({ user: { id: 'u1' } as never });
});

describe('<StartHome>', () => {
  it('an empty workspace shows the questions as links into the flow', () => {
    mount(true);
    const list = within(screen.getByRole('list', { name: 'Business questions' }));
    expect(list.getAllByRole('link')).toHaveLength(8);
    expect(list.getByRole('link', { name: /How much will I sell/ })).toHaveAttribute('href', '/workspaces/w1/start?q=sales');
    expect(screen.getByRole('link', { name: 'All questions' })).toHaveAttribute('href', '/workspaces/w1/start');
  });

  it('a started question that is not finished offers to continue, even with projects', () => {
    writeStartProgress('u1', 'w1', { question: 'discount', dataSourceId: 'ds1' });
    mount(false);
    expect(screen.getByText('Continue where you left off')).toBeInTheDocument();
    expect(screen.getByText('Who should get the discount?')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Continue' })).toHaveAttribute('href', '/workspaces/w1/start?q=discount');
    expect(screen.queryByRole('list', { name: 'Business questions' })).toBeNull();
  });

  it('renders nothing with projects and nothing pending', () => {
    writeStartProgress('u1', 'w1', { question: 'leave', done: true });
    const { container } = mount(false);
    expect(container).toBeEmptyDOMElement();
  });
});
