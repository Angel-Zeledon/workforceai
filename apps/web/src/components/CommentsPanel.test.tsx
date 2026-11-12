import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { CommentRead, ProjectAccess, ProjectMember } from '@/api/types';
import { CommentsPanel } from './CommentsPanel';
import { mentionQuery } from './comments.helpers';

const listMock = vi.fn();
const createMock = vi.fn();
const updateMock = vi.fn();
const removeMock = vi.fn();
const accessMock = vi.fn();
const membersMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  commentsApi: {
    list: (...a: unknown[]) => listMock(...a),
    create: (...a: unknown[]) => createMock(...a),
    update: (...a: unknown[]) => updateMock(...a),
    remove: (...a: unknown[]) => removeMock(...a),
  },
  projectMembersApi: {
    access: (...a: unknown[]) => accessMock(...a),
    list: (...a: unknown[]) => membersMock(...a),
  },
}));

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

function access(role: ProjectAccess['role']): ProjectAccess {
  return {
    project_id: 'p1',
    workspace_id: 'w1',
    role,
    can_edit: role !== 'viewer',
    can_manage: role === 'owner',
    default_role: 'editor',
  };
}

const member = (handle: string, name: string): ProjectMember => ({
  user_id: `u-${handle}`,
  email: `${handle}@example.com`,
  display_name: name,
  handle,
  workspace_role: 'member',
  explicit_role: null,
  role: 'editor',
  source: 'default',
  is_active: true,
  default_role: 'editor',
  workspace_read_only: false,
});

const comment = (over: Partial<CommentRead> = {}): CommentRead => ({
  id: 'c1',
  project_id: 'p1',
  target_type: 'experiment',
  target_id: 'e1',
  author: { id: 'u-alice', display_name: 'Alice', email: 'alice@example.com' },
  body: 'Looks good @bob',
  mentions: [{ user_id: 'u-bob', display_name: 'Bob', handle: 'bob' }],
  created_at: new Date().toISOString(),
  edited_at: null,
  can_edit: true,
  can_delete: true,
  ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  membersMock.mockResolvedValue({
    default_role: 'editor',
    items: [member('alice', 'Alice'), member('bob', 'Bob')],
  });
});

describe('mentionQuery', () => {
  it('finds the handle being typed', () => {
    expect(mentionQuery('hi @bo', 6)).toBe('bo');
    expect(mentionQuery('hi @', 4)).toBe('');
    expect(mentionQuery('mail a@b', 8)).toBeNull();
    expect(mentionQuery('no mention', 10)).toBeNull();
  });
});

describe('<CommentsPanel>', () => {
  it('shows the empty state and posts a comment', async () => {
    listMock.mockResolvedValue({ items: [], total: 0 });
    accessMock.mockResolvedValue(access('editor'));
    createMock.mockResolvedValue(comment());
    const user = userEvent.setup();
    render(wrap(<CommentsPanel target="experiment" targetId="e1" projectId="p1" />));

    expect(await screen.findByText('No comments yet')).toBeInTheDocument();
    const box = await screen.findByRole('textbox', { name: 'Write a comment' });
    await user.type(box, 'Ship it');
    await user.click(screen.getByRole('button', { name: 'Comment' }));
    expect(createMock).toHaveBeenCalledWith('experiment', 'e1', 'Ship it');
  });

  it('renders comments with highlighted mentions and author actions', async () => {
    listMock.mockResolvedValue({ items: [comment()], total: 1 });
    accessMock.mockResolvedValue(access('editor'));
    render(wrap(<CommentsPanel target="experiment" targetId="e1" projectId="p1" />));

    expect(await screen.findByText('Alice')).toBeInTheDocument();
    expect(document.querySelector('[data-mention="bob"]')).not.toBeNull();
    expect(screen.getByRole('button', { name: 'Edit comment' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Delete comment' })).toBeInTheDocument();
  });

  it('hides the composer and actions for viewers', async () => {
    listMock.mockResolvedValue({
      items: [comment({ can_edit: false, can_delete: false })],
      total: 1,
    });
    accessMock.mockResolvedValue(access('viewer'));
    render(wrap(<CommentsPanel target="run" targetId="r1" projectId="p1" />));

    expect(await screen.findByText(/read-only access/)).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Edit comment' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Delete comment' })).toBeNull();
  });

  it('edits and deletes after confirmation', async () => {
    listMock.mockResolvedValue({ items: [comment()], total: 1 });
    accessMock.mockResolvedValue(access('editor'));
    updateMock.mockResolvedValue(comment({ body: 'Updated' }));
    removeMock.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(wrap(<CommentsPanel target="experiment" targetId="e1" projectId="p1" />));

    await user.click(await screen.findByRole('button', { name: 'Edit comment' }));
    const box = screen.getByRole('textbox', { name: 'Edit comment' });
    await user.clear(box);
    await user.type(box, 'Updated');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(updateMock).toHaveBeenCalledWith('c1', 'Updated');

    await waitFor(() => expect(screen.queryByRole('textbox', { name: 'Edit comment' })).toBeNull());
    await user.click(screen.getByRole('button', { name: 'Delete comment' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Delete this comment?');
    expect(removeMock).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Delete' }));
    expect(removeMock).toHaveBeenCalledWith('c1');
  });

  it('suggests members after @ and inserts the handle', async () => {
    listMock.mockResolvedValue({ items: [], total: 0 });
    accessMock.mockResolvedValue(access('editor'));
    render(wrap(<CommentsPanel target="experiment" targetId="e1" projectId="p1" />));

    const box = (await screen.findByRole('textbox', {
      name: 'Write a comment',
    })) as HTMLTextAreaElement;
    await waitFor(() => expect(membersMock).toHaveBeenCalled());
    fireEvent.change(box, { target: { value: 'cc @bo', selectionStart: 6 } });
    const option = await screen.findByRole('option', { name: /Bob/ });
    fireEvent.mouseDown(option);
    expect(box.value).toBe('cc @bob ');
  });
});
