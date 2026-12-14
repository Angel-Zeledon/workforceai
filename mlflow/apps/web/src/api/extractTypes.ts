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

/** Evidence-based confidence: never the number the AI reports about itself. */
export type ConfidenceBand = 'high' | 'medium' | 'low' | 'none';

export interface BandStats {
  rows: number;
  reviewed: number;
  correct: number;
  accuracy: number | null;
  low: number | null;
  high: number | null;
}

export interface ExtractCalibration {
  bands: Record<'high' | 'medium' | 'low', BandStats>;
  reviewed: number;
}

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
    agreement_auto_rows: number;
    agreement_sample: number;
    review_sample: number;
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
  band: ConfidenceBand;
  reasons: string[];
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
    agreement_tokens_full: number;
    agreement_default_fraction: number;
    agreement_auto_rows: number;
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
  agreement_fraction: number | null;
  calibration: ExtractCalibration | null;
  preview: ExtractPreview | null;
  output_dataset_id: string | null;
  output_columns: string[] | null;
}

export interface ReviewItem {
  row: number;
  kind: 'low' | 'sample';
  text: string | null;
  band: ConfidenceBand;
  reasons: string[];
  values: Record<string, string | number | null>;
  undetermined: boolean;
}

export interface ReviewProgress {
  pool_total: number;
  pool_low: number;
  pool_reviewed: number;
  reviewed_total: number;
  calibration: ExtractCalibration;
}

export interface ReviewQueue extends ReviewProgress {
  mode: ExtractMode;
  labels: string[];
  fields: ExtractFieldInput[];
  items: ReviewItem[];
}
