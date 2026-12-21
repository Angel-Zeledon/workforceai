import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/knowledge', () => ({
  knowledgeApi: { summary: vi.fn(), documents: vi.fn(), upload: vi.fn(), remove: vi.fn(), ask: vi.fn() },
}));

import { knowledgeApi } from '@/api/knowledge';
import { Knowledge } from '@/pages/Knowledge';

const summary = (over: Record<string, unknown> = {}) => ({
  documents: 1,
  chunks: 4,
  limits: { max_documents: 50, max_chunks: 5000, max_file_mb: 10, max_pages: 200, kinds: ['pdf'], max_question_chars: 500 },
  llm_available: true,
  retrieval: 'keyword',
  can_write: true,
  ...over,
});
const doc = {
  id: 'd1',
  name: 'handbook.pdf',
  kind: 'pdf',
  size_bytes: 2048,
  pages: 3,
  chunk_count: 4,
  char_count: 900,
  dense: false,
  created_at: '2026-12-07T10:00:00Z',
};

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/knowledge']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/:tab" element={<Knowledge />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Knowledge settings', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(knowledgeApi.summary).mockResolvedValue(summary() as never);
    vi.mocked(knowledgeApi.documents).mockResolvedValue([doc] as never);
  });

  it('lists documents and shows the upload for writers', async () => {
    setup();
    expect(await screen.findByText('handbook.pdf')).toBeInTheDocument();
    expect(screen.getByLabelText('Choose a file')).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: 'Open RAG pipelines' })).toHaveLength(1);
  });

  it('hides upload and delete from viewers', async () => {
    vi.mocked(knowledgeApi.summary).mockResolvedValue(summary({ can_write: false }) as never);
    setup();
    await screen.findByText('handbook.pdf');
    expect(screen.queryByLabelText('Choose a file')).toBeNull();
    expect(screen.queryByRole('button', { name: /Delete handbook/ })).toBeNull();
    expect(screen.getByText(/Only editors and admins/)).toBeInTheDocument();
  });

  it('shows an answer with numbered sources', async () => {
    vi.mocked(knowledgeApi.ask).mockResolvedValue({
      status: 'answered',
      reason: null,
      answer: 'Thirty days [1].',
      note: null,
      risk_flags: [],
      sources: [{ n: 1, document_id: 'd1', document: 'handbook.pdf', page: 2, ordinal: 0, excerpt: 'within 30 days', cited: true }],
      model: 'm',
      retrieval: 'keyword',
      advisory: true,
    });
    setup();
    await screen.findByText('handbook.pdf');
    await userEvent.type(screen.getByLabelText('Ask your documents'), 'refund window?');
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
    expect(await screen.findByText(/within 30 days/)).toBeInTheDocument();
    expect(screen.getByText('page 2')).toBeInTheDocument();
    expect(screen.getByText(/Check the sources/)).toBeInTheDocument();
  });

  it("says I don't know when retrieval is weak", async () => {
    vi.mocked(knowledgeApi.ask).mockResolvedValue({
      status: 'no_answer',
      reason: 'weak_retrieval',
      answer: null,
      note: null,
      risk_flags: [],
      sources: [],
      model: null,
      retrieval: 'keyword',
      advisory: true,
    });
    setup();
    await screen.findByText('handbook.pdf');
    await userEvent.type(screen.getByLabelText('Ask your documents'), 'who won?');
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
    expect(await screen.findByText("I don't know")).toBeInTheDocument();
  });

  it('asks for a model when none is set up', async () => {
    vi.mocked(knowledgeApi.summary).mockResolvedValue(summary({ llm_available: false }) as never);
    setup();
    expect(await screen.findByText(/needs an AI model/)).toBeInTheDocument();
  });

  it('deletes after confirming', async () => {
    vi.mocked(knowledgeApi.remove).mockResolvedValue(undefined);
    setup();
    await userEvent.click(await screen.findByRole('button', { name: /Delete handbook/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(knowledgeApi.remove).toHaveBeenCalledWith('ws-1', 'd1'));
  });
});
