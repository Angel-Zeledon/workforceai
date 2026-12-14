/** Ask your documents: the workspace knowledge base. */
import { api } from '@/api/client';

export interface KnowledgeSummary {
  documents: number;
  chunks: number;
  limits: {
    max_documents: number;
    max_chunks: number;
    max_file_mb: number;
    max_pages: number;
    kinds: string[];
    max_question_chars: number;
  };
  llm_available: boolean;
  retrieval: 'keyword' | 'hybrid';
  can_write: boolean;
}

export interface KnowledgeDocument {
  id: string;
  name: string;
  kind: 'pdf' | 'docx' | 'txt' | 'md';
  size_bytes: number;
  pages: number | null;
  chunk_count: number;
  char_count: number;
  dense: boolean;
  created_at: string;
}

export interface KnowledgeSource {
  n: number;
  document_id: string;
  document: string;
  page: number | null;
  ordinal: number;
  excerpt: string;
  cited: boolean;
}

export interface KnowledgeAnswer {
  status: 'answered' | 'no_answer';
  reason: 'no_documents' | 'weak_retrieval' | 'model_declined' | null;
  answer: string | null;
  note: string | null;
  risk_flags: string[];
  sources: KnowledgeSource[];
  model: string | null;
  retrieval: 'keyword' | 'hybrid';
  advisory: true;
}

export const knowledgeApi = {
  summary: (ws: string) => api.get<KnowledgeSummary>(`/workspaces/${ws}/knowledge`).then((r) => r.data),
  documents: (ws: string) =>
    api.get<KnowledgeDocument[]>(`/workspaces/${ws}/knowledge/documents`).then((r) => r.data),
  upload: (ws: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return api.post<KnowledgeDocument>(`/workspaces/${ws}/knowledge/documents`, fd).then((r) => r.data);
  },
  remove: (ws: string, id: string) =>
    api.delete(`/workspaces/${ws}/knowledge/documents/${id}`).then(() => undefined),
  ask: (ws: string, question: string) =>
    api.post<KnowledgeAnswer>(`/llm/workspaces/${ws}/knowledge/ask`, { question }).then((r) => r.data),
};
