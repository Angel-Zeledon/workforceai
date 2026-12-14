/**
 * Where a person is in "Start with a question", per user and workspace. Ids
 * only (no data), in localStorage under an app prefix that sign-out wipes.
 * Every access is wrapped: blocked storage just means "no memory".
 */
import { isQuestionId, type ColumnMap, type QuestionId, type RoleId } from './questions';

export interface StartProgress {
  question: QuestionId;
  /** The table chosen in the data step. */
  dataSourceId?: string;
  /** Columns the person confirmed for each role ('' = not in the file). */
  map?: ColumnMap;
  /** Agency mode: the client the project is for. */
  clientId?: string;
  /** The training started by the flow. */
  runId?: string;
  /** The answer was opened (the flow is finished). */
  done?: boolean;
}

const PREFIX = 'mlflow.flow.start.';
const keyFor = (userId: string | null | undefined, wsId: string) => `${PREFIX}${userId || 'anonymous'}.${wsId}`;

const ROLES: RoleId[] = ['customer', 'date', 'amount', 'product', 'quantity', 'series', 'treatment', 'outcome', 'id'];

function str(v: unknown): string | undefined {
  return typeof v === 'string' && v.length > 0 && v.length <= 256 ? v : undefined;
}

export function readStartProgress(userId: string | null | undefined, wsId: string): StartProgress | null {
  try {
    const raw = localStorage.getItem(keyFor(userId, wsId));
    if (!raw) return null;
    const v = JSON.parse(raw) as Record<string, unknown>;
    if (!v || typeof v !== 'object' || !isQuestionId(v.question as string)) return null;
    const out: StartProgress = { question: v.question as QuestionId };
    const ds = str(v.dataSourceId);
    if (ds) out.dataSourceId = ds;
    const client = str(v.clientId);
    if (client) out.clientId = client;
    const run = str(v.runId);
    if (run) out.runId = run;
    if (v.done === true) out.done = true;
    if (v.map && typeof v.map === 'object') {
      const map: ColumnMap = {};
      for (const role of ROLES) {
        const col = (v.map as Record<string, unknown>)[role];
        if (typeof col === 'string' && col.length <= 256) map[role] = col;
      }
      out.map = map;
    }
    return out;
  } catch {
    return null;
  }
}

export function writeStartProgress(
  userId: string | null | undefined,
  wsId: string,
  progress: StartProgress | null,
): void {
  try {
    if (progress) localStorage.setItem(keyFor(userId, wsId), JSON.stringify(progress));
    else localStorage.removeItem(keyFor(userId, wsId));
  } catch {
    /* storage unavailable: progress lasts for this view only */
  }
}
