/**
 * Interface-language text for an engine event.
 *
 * The engine writes English `message`s ("Trained lr", "✓ rf (3/12) — Accuracy
 * 0.9"). Its `kind` and `payload` are stable, so the log composes the sentence
 * from `runs:eventLog.msg.<kind>` and the payload instead. An event whose kind
 * has no string here (a newer engine, `warning`, `error`: free text) returns
 * `null`; the caller then shows the raw message. For known kinds the raw message
 * is still offered under "Technical details".
 */
import type { TFunction } from 'i18next';

type Payload = Record<string, unknown> | null | undefined;
type LooseT = (key: string, options?: Record<string, unknown>) => string;

/** Event kind -> message key (`eventLog.msg.<key>`). `warning` / `error` are free text on purpose. */
const KEYS: Record<string, string> = {
  'experiment.started': 'experimentStarted',
  'experiment.fitted': 'experimentFitted',
  'experiment.finished': 'experimentFinished',
  'preprocessor.started': 'preprocessorStarted',
  'preprocessor.fitted': 'preprocessorFitted',
  'data.split': 'dataSplit',
  'model.create.started': 'createStarted',
  'model.created': 'created',
  'model.compare.started': 'compareStarted',
  'model.compared': 'compared',
  'model.compare.finished': 'compareFinished',
  'model.tune.started': 'tuneStarted',
  'model.tuned': 'tuned',
  'model.ensemble.started': 'ensembleStarted',
  'model.ensembled': 'ensembled',
  'model.blend.started': 'blendStarted',
  'model.blended': 'blended',
  'model.stack.started': 'stackStarted',
  'model.stacked': 'stacked',
  'model.calibrate.started': 'calibrateStarted',
  'model.calibrated': 'calibrated',
  'model.finalized': 'finalized',
  'model.predicted': 'predicted',
  'model.saved': 'saved',
  'model.loaded': 'loaded',
};

function num(v: unknown): number | undefined {
  return typeof v === 'number' && Number.isFinite(v) ? v : undefined;
}

function str(v: unknown): string | undefined {
  return typeof v === 'string' && v ? v : undefined;
}

/**
 * The localized sentence for an event, or `null` for an unknown kind.
 * `modelName` turns an engine id ("rf") into its catalogue name.
 */
export function eventMessage(
  t: TFunction<'runs'>,
  event: { kind: string; payload?: Payload },
  modelName: (id: string) => string,
): string | null {
  const key = KEYS[event.kind];
  if (!key) return null;
  const p = event.payload ?? {};
  const tt = t as unknown as LooseT;
  const id = str(p.model_id) ?? str(p.estimator);
  const model = id ? modelName(id) : undefined;
  const rank = num(p.rank_index);
  const total = num(p.n_candidates);
  const count = num(p.n_candidates) ?? num(p.n_models) ?? num(p.n_succeeded);
  const winner = str(p.winner);

  let variant = key;
  const params: Record<string, unknown> = {};
  switch (event.kind) {
    case 'experiment.started': {
      const rows = num(p.rows);
      if (rows !== undefined) {
        params.count = rows;
        if (str(p.target)) {
          variant = 'experimentStartedRows';
          params.target = p.target;
        } else variant = 'experimentStartedRowsNoTarget';
      }
      break;
    }
    case 'model.compare.started':
    case 'model.blend.started':
    case 'model.stack.started': {
      if (count !== undefined) {
        variant = `${key}Count`;
        params.count = count;
      }
      break;
    }
    case 'model.compared': {
      const failed = p.status === 'failed';
      variant = failed ? 'comparedFailed' : 'comparedOk';
      if (model) {
        params.model = model;
        if (rank !== undefined && total !== undefined) {
          variant += 'Indexed';
          params.index = rank + 1;
          params.total = total;
        }
      } else variant += 'Anon';
      break;
    }
    case 'model.compare.finished': {
      const succeeded = num(p.n_succeeded);
      if (succeeded !== undefined) {
        params.count = succeeded;
        if (winner) {
          variant = 'compareFinishedWinner';
          params.winner = modelName(winner);
        } else variant = 'compareFinishedNoWinner';
      }
      break;
    }
    case 'model.create.started':
    case 'model.created':
    case 'model.tune.started':
    case 'model.tuned':
    case 'model.ensemble.started':
    case 'model.calibrate.started':
    case 'model.finalized': {
      if (model) {
        variant = `${key}Model`;
        params.model = model;
      }
      break;
    }
    default:
      break;
  }
  return tt(`eventLog.msg.${variant}`, params);
}
