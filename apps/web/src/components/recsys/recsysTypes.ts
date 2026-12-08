/** Shapes of the recommender routes (`/recommenders`). */

export type RecsysMethod = 'auto' | 'als' | 'svd';

export interface RecsysScores {
  precision: number;
  recall: number;
  hit_rate: number;
  coverage: number;
}

export interface RecsysEvaluation {
  k: number;
  test_users: number;
  split: 'time' | 'random';
  model: RecsysScores;
  popularity: RecsysScores;
  beats_popularity: boolean;
}

export interface RecsysSampling {
  before: { interactions: number; users: number; items: number };
  after: { interactions: number; users: number; items: number };
}

export interface RecsysMetrics {
  method: 'als' | 'svd';
  evaluation: RecsysEvaluation | null;
  compared: Record<string, RecsysScores | null> | null;
  notes: string[];
  sampling: RecsysSampling | null;
}

export interface Recommender {
  id: string;
  workspace_id: string;
  data_source_id: string | null;
  name: string;
  user_column: string;
  item_column: string;
  value_column: string | null;
  time_column: string | null;
  method: 'als' | 'svd';
  k: number;
  n_users: number;
  n_items: number;
  n_interactions: number;
  metrics: RecsysMetrics;
  created_at: string;
  created_by: string;
  /** null = follow what the data shows. */
  allow_repeat: boolean | null;
  repeat: { detected: boolean; pair_rate: number | null; effective: boolean; evaluated: boolean };
  auto_refresh: boolean;
  refresh: { status: 'ok' | 'failed'; at: string; trigger: string; code?: string } | null;
  catalog: CatalogSummary | null;
  endpoint: string;
}

export interface CatalogSummary {
  count: number;
  hidden: number;
  new: number;
  updated_at: string;
}

export interface CatalogItem {
  item: string;
  available: boolean;
  discontinued: boolean;
  category: string | null;
  margin: number | null;
}

export interface RecommenderCreate {
  name: string;
  data_source_id: string;
  user_column: string;
  item_column: string;
  value_column?: string | null;
  time_column?: string | null;
  method?: RecsysMethod;
  k?: number;
  allow_repeat?: boolean | null;
  auto_refresh?: boolean;
}

export interface RecommenderUpdate {
  /** null puts it back to automatic; leave out to keep. */
  allow_repeat?: boolean | null;
  auto_refresh?: boolean;
}

export interface RecommendResult {
  user: string;
  known: boolean;
  source: 'model' | 'popular';
  exclude_seen?: boolean;
  items: { item: string; score: number; source?: 'model' | 'popular' | 'new' }[];
}

export interface SimilarResult {
  item: string;
  items: { item: string; score: number }[];
}
