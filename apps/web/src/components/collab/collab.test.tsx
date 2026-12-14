import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useState } from 'react';
import * as Y from 'yjs';
import { cellsOf, seedDoc, setCellSource } from '@/collab/model';
import type { CollabPeer } from '@/collab/provider';
import { CollabBar } from './CollabBar';
import { CollabCells } from './CollabCells';
import { CommentsPanel } from './CommentsPanel';

const api = vi.hoisted(() => ({
  comments: vi.fn(),
  comment: vi.fn(),
  editComment: vi.fn(),
  deleteComment: vi.fn(),
}));
vi.mock('@/api/endpoints', () => ({ collabApi: api }));

const peer = (over: Partial<CollabPeer> = {}): CollabPeer => ({
  conn: 'p1',
  user: { id: 'u2', name: 'Ana Ruiz' },
  color: '#e4572e',
  role: 'editor',
  p: null,
  ...over,
});

function doc() {
  const d = new Y.Doc();
  seedDoc(d, {
    nbformat: 4,
    cells: [
      { id: 'c1', cell_type: 'code', source: 'print(1)' },
      { id: 'c2', cell_type: 'markdown', source: 'notes' },
    ],
  });
  return d;
}

function Cells({ d, canEdit = true, peers = [] as CollabPeer[], onSelect = vi.fn(), onPresence = vi.fn() }: { d: Y.Doc; canEdit?: boolean; peers?: CollabPeer[]; onSelect?: ReturnType<typeof vi.fn>; onPresence?: ReturnType<typeof vi.fn> }) {
  return (
    <CollabCells
      doc={d}
      peers={peers}
      canEdit={canEdit}
      selected={null}
      commentCounts={{ c1: 2 }}
      onSelect={onSelect}
      onPresence={onPresence}
    />
  );
}

describe('CollabCells', () => {
  it('writes what is typed into the shared document and shares the cursor', async () => {
    const d = doc();
    const onPresence = vi.fn();
    render(<Cells d={d} onPresence={onPresence} />);
    const box = screen.getByRole('textbox', { name: /contents of cell 1/i });
    await userEvent.type(box, '!');
    expect(cellsOf(d)[0].source).toBe('print(1)!');
    expect(onPresence).toHaveBeenCalledWith(expect.objectContaining({ cell: 'c1' }));
  });

  it('shows another person\'s edit and who is in which cell', async () => {
    const d = doc();
    render(<Cells d={d} peers={[peer({ p: { cell: 'c2', typing: true } })]} />);
    expect(screen.getByText(/Ana Ruiz/)).toBeInTheDocument();
    setCellSource(d, 'c2', 'notes from Ana');
    await waitFor(() => expect(screen.getByRole('textbox', { name: /contents of cell 2/i })).toHaveValue('notes from Ana'));
  });

  it('keeps the caret where it was when someone types before it', async () => {
    const d = doc();
    render(<Cells d={d} />);
    const box = screen.getByRole('textbox', { name: /contents of cell 1/i }) as HTMLTextAreaElement;
    box.focus();
    box.setSelectionRange(8, 8); // the end of "print(1)"
    fireEvent.keyUp(box);
    setCellSource(d, 'c1', '# hi\nprint(1)');
    await waitFor(() => expect(box.value).toBe('# hi\nprint(1)'));
    expect(box.selectionStart).toBe(13);
  });

  it('is read only for a viewer', () => {
    render(<Cells d={doc()} canEdit={false} />);
    expect(screen.getByRole('textbox', { name: /contents of cell 1/i })).toBeDisabled();
    expect(screen.queryByRole('button', { name: /delete cell/i })).toBeNull();
  });

  it('adds, moves, retypes and deletes cells', async () => {
    const d = doc();
    render(<Cells d={d} />);
    await userEvent.click(within(screen.getByRole('region', { name: /cell 1/i })).getByRole('button', { name: /add a cell below/i }));
    expect(cellsOf(d)).toHaveLength(3);
    expect(cellsOf(d)[0].id).toBe('c1');
    await userEvent.click(within(screen.getByRole('region', { name: /cell 2/i })).getByRole('button', { name: /move up/i }));
    expect(cellsOf(d)[0].id).not.toBe('c1');
    await userEvent.selectOptions(within(screen.getByRole('region', { name: /cell 2/i })).getByRole('combobox'), 'markdown');
    expect(cellsOf(d)[1].type).toBe('markdown');
    await userEvent.click(within(screen.getByRole('region', { name: /cell 1/i })).getByRole('button', { name: /delete cell/i }));
    expect(cellsOf(d)).toHaveLength(2);
  });
});

describe('CollabBar', () => {
  const base = {
    status: 'live' as const,
    role: 'editor' as const,
    capped: false,
    peers: [peer()],
    me: peer({ conn: 'me', user: { id: 'u1', name: 'Me Myself' } }),
    saving: false,
    commentCount: 3,
    commentsOpen: false,
    onSave: vi.fn(),
    onVersions: vi.fn(),
    onToggleComments: vi.fn(),
  };

  it('shows the connection, who is here and the comment count', async () => {
    const onSave = vi.fn();
    render(<CollabBar {...base} onSave={onSave} />);
    expect(screen.getByRole('status')).toHaveTextContent('Live');
    expect(screen.getByText('and 1 other')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /comments \(3\)/i })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /save a version/i }));
    expect(onSave).toHaveBeenCalled();
  });

  it('cannot save for a viewer, and says why when the editor limit was reached', () => {
    render(<CollabBar {...base} role="viewer" capped />);
    expect(screen.getByRole('button', { name: /save a version/i })).toBeDisabled();
    expect(screen.getByText(/most editors this evaluation allows/i)).toBeInTheDocument();
  });

  it('tells you your edits are kept while offline', () => {
    render(<CollabBar {...base} status="offline" />);
    expect(screen.getByText(/your edits are kept here/i)).toBeInTheDocument();
  });
});

const C = (over: object) => ({
  id: 'k1',
  notebook_id: 'n1',
  cell_id: 'c1',
  parent_id: null,
  body: 'check this',
  quote: 'print(1)',
  author: { id: 'u2', display_name: 'Ana Ruiz', email: 'ana@x.io' },
  mentions: [],
  created_at: '2026-12-14T10:00:00Z',
  edited_at: null,
  resolved: false,
  resolved_at: null,
  resolved_by: null,
  can_edit: false,
  can_resolve: true,
  can_delete: false,
  ...over,
});

function Panel({ canWrite = true }: { canWrite?: boolean }) {
  const [qc] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: false } } }));
  const [selected, setSelected] = useState<string | null>('c1');
  return (
    <QueryClientProvider client={qc}>
      <CommentsPanel
        notebookId="n1"
        canWrite={canWrite}
        cells={[
          { id: 'c1', index: 0, firstLine: 'print(1)' },
          { id: 'c2', index: 1, firstLine: 'notes' },
        ]}
        selected={selected}
        onSelect={setSelected}
        tick={0}
      />
    </QueryClientProvider>
  );
}

describe('CommentsPanel', () => {
  beforeEach(() => {
    Object.values(api).forEach((f) => f.mockReset());
    api.comments.mockResolvedValue({
      items: [
        C({}),
        C({ id: 'k2', parent_id: 'k1', body: 'done', author: { id: 'u3', display_name: 'Bo', email: 'b@x.io' } }),
        C({ id: 'k3', cell_id: 'c2', body: 'old thread', resolved: true }),
      ],
      total: 3,
    });
  });

  it('lists open threads with their replies and hides resolved ones', async () => {
    render(<Panel />);
    expect(await screen.findByText('check this')).toBeInTheDocument();
    expect(screen.getByText('done')).toBeInTheDocument();
    expect(screen.queryByText('old thread')).toBeNull();
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /show comments/i }), 'resolved');
    expect(await screen.findByText('old thread')).toBeInTheDocument();
  });

  it('posts a comment on the selected cell, with the cell\'s first line as the quote', async () => {
    api.comment.mockResolvedValue(C({ id: 'k9' }));
    render(<Panel />);
    await screen.findByText('check this');
    await userEvent.type(screen.getByRole('textbox', { name: /new comment/i }), 'hello @bo');
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() =>
      expect(api.comment).toHaveBeenCalledWith('n1', { cell_id: 'c1', body: 'hello @bo', quote: 'print(1)' }),
    );
  });

  it('resolves a thread', async () => {
    api.editComment.mockResolvedValue(C({ resolved: true }));
    render(<Panel />);
    await screen.findByText('check this');
    await userEvent.click(screen.getByRole('button', { name: /resolve/i }));
    await waitFor(() => expect(api.editComment).toHaveBeenCalledWith('n1', 'k1', { body: undefined, resolved: true }));
  });

  it('is read only for someone who can only read', async () => {
    render(<Panel canWrite={false} />);
    await screen.findByText('check this');
    expect(screen.queryByRole('textbox', { name: /new comment/i })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Reply' })).toBeNull();
  });
});
