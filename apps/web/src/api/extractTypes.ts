export type ExtractMode = 'classify' | 'extract';
export type ExtractFieldType = 'text' | 'number' | 'date' | 'enum';
export type ExtractStatus =
  | 'previewed'
  | 'queued'
  | 'running'
  | 'paused'
  | 'succeeded'
  | 'failed'
  | 'cancelled';

export interface ExtractOptions {
  rows: number;
  columns: { name: string; kind: string; text_candidate: boolean }[];
  limits: {
    max_rows: number;
    preview_rows: number;
    min_labels: number;
    max_labels: number;
    max_fields: number;
    max_examples: number;
    cell_chars: number;
    min_budget_tokens: number;
  };
  field_types: ExtractFieldType[];
  llm_available: boolean;
  sharing_allowed: boolean;
  provider: string | null;
}

export interface ExtractFieldInput {
  name: string;
  type: ExtractFieldType;
  description?: string;
  options?: string[];
}

export interface ExtractSpecInput {
  mode: ExtractMode;
  text_column: string;
  labels?: string[];
  fields?: ExtractFieldInput[];
  examples?: { text: string; label: string }[];
  instruction?: string;
  mask_pii: boolean;
  true_label_column?: string;
}

export interface ExtractPreviewRow {
  row: number;
  snippet: string;
  values: Record<string, string | number | null>;
  confidence: number;
  undetermined: boolean;
  reason: string | null;
  true?: string;
}

export interface ExtractPreview {
  rows: ExtractPreviewRow[];
  estimate: {
    rows: number;
    rows_with_text: number;
    calls: number;
    tokens_in: number;
    tokens_out: number;
    tokens_total: number;
  };
  accuracy: {
    column: string;
    compared: number;
    correct: number;
    accuracy: number | null;
    skipped: number;
    mismatches: { true: string; predicted: string | null }[];
  } | null;
  undetermined: number;
}

export interface ExtractJob {
  id: string;
  data_source_id: string;
  status: ExtractStatus;
  stale: boolean;
  stop_reason: string | null;
  error_code: string | null;
  mode: ExtractMode;
  text_column: string;
  provider: string | null;
  total_rows: number;
  done_rows: number;
  undetermined_rows: number;
  tokens_used: number;
  budget_tokens: number | null;
  preview: ExtractPreview | null;
  output_dataset_id: string | null;
  output_columns: string[] | null;
}
