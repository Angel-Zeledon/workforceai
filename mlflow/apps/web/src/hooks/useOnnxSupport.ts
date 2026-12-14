/**
 * Whether a trained model can be downloaded as ONNX.
 *
 * ONNX cannot represent every pipeline (text features, XGBoost, ...). Instead
 * of offering the file and answering an error, the download menus ask the
 * server first (`GET .../export/onnx/support`, which converts nothing) and
 * disable the entry with the reason. Answers are cached per trial; a failed
 * check (offline, no permission) leaves the entry enabled, since the download
 * itself still reports a refusal.
 */
import { useEffect, useState } from 'react';
import { runsApi } from '@/api/endpoints';
import type { OnnxSupport } from '@/api/endpoints';
import { localizeCode } from '@/api/errors';

const cache = new Map<string, OnnxSupport>();
const pending = new Map<string, Promise<OnnxSupport | null>>();

function load(runId: string, trialId: string): Promise<OnnxSupport | null> {
  const key = `${runId}:${trialId}`;
  const hit = cache.get(key);
  if (hit) return Promise.resolve(hit);
  let p = pending.get(key);
  if (!p) {
    p = Promise.resolve()
      .then(() => runsApi.trialOnnxSupport(runId, trialId))
      .then((s) => {
        cache.set(key, s);
        return s;
      })
      .catch(() => null)
      .finally(() => pending.delete(key));
    pending.set(key, p);
  }
  return p;
}

/** The support answer for a trial, loaded once `enabled` turns true (`null` until known). */
export function useOnnxSupport(
  runId: string,
  trialId: string,
  enabled: boolean,
): OnnxSupport | null {
  const [answer, setAnswer] = useState<OnnxSupport | null>(
    () => cache.get(`${runId}:${trialId}`) ?? null,
  );
  useEffect(() => {
    if (!enabled || !trialId) return;
    let live = true;
    void load(runId, trialId).then((s) => {
      if (live && s) setAnswer(s);
    });
    return () => {
      live = false;
    };
  }, [enabled, runId, trialId]);
  return answer;
}

/** Why ONNX is not offered, in the interface language; `null` when it is (or unknown). */
export function onnxRefusal(support: OnnxSupport | null | undefined): string | null {
  if (!support || support.supported) return null;
  return localizeCode(support.code, support.params, null);
}

/** Test helper: forget what was learnt. */
export function resetOnnxSupportCache(): void {
  cache.clear();
  pending.clear();
}
