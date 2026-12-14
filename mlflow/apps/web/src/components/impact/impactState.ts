/**
 * The numbers a person typed into the Impact calculator, kept per user and
 * pipeline (`my-state` key `impact:<pipeline>`), so they follow them to
 * another device and nobody else sees them.
 */
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';
import { projectStateApi } from '@/api/projectState';
import type { DecisionValuesBody } from '@/api/decision';
import type { ClassificationInputs, ErrorInputs } from './impactMath';

export const CURRENCIES = ['USD', 'EUR', 'GBP', 'MXN', 'COP', 'ARS', 'CLP', 'PEN', 'BRL'] as const;

/** Text as typed, so a half-written number is never rewritten under the cursor. */
export interface ImpactSaved {
  v: 1;
  currency: string;
  cases: string;
  value: string;
  actCost: string;
  missCost: string;
  /** Value of correctly not acting on a negative. */
  tnValue: string;
  /** Most cases that can be acted on per period; blank means no limit. */
  capacity: string;
  /** Percent, 0..100. */
  successPct: string;
  overCost: string;
  underCost: string;
}

export const EMPTY_IMPACT: ImpactSaved = {
  v: 1,
  currency: 'USD',
  cases: '',
  value: '',
  actCost: '',
  missCost: '',
  tnValue: '',
  capacity: '',
  successPct: '100',
  overCost: '',
  underCost: '',
};

/** A typed amount: blank, negative or not a number counts as 0. */
export function parseAmount(text: string): number {
  const n = Number(String(text).trim().replace(',', '.'));
  return Number.isFinite(n) && n > 0 ? n : 0;
}

export function classificationInputs(s: ImpactSaved): ClassificationInputs {
  const pct = s.successPct.trim() === '' ? 100 : parseAmount(s.successPct);
  return {
    cases: parseAmount(s.cases),
    value: parseAmount(s.value),
    actCost: parseAmount(s.actCost),
    missCost: parseAmount(s.missCost),
    tnValue: parseAmount(s.tnValue),
    capacity: parseAmount(s.capacity),
    success: Math.min(100, pct) / 100,
  };
}

export function errorInputs(s: ImpactSaved): ErrorInputs {
  return { cases: parseAmount(s.cases), overCost: parseAmount(s.overCost), underCost: parseAmount(s.underCost) };
}

/** Enough numbers to price anything. */
export function isConfigured(kind: 'classification' | 'regression' | 'forecast', s: ImpactSaved): boolean {
  if (parseAmount(s.cases) <= 0) return false;
  if (kind === 'classification') return parseAmount(s.value) > 0 || parseAmount(s.missCost) > 0;
  return parseAmount(s.overCost) > 0 || parseAmount(s.underCost) > 0;
}

/** Normalises whatever is stored (older or hand-edited values) to a full record. */
export function readSaved(value: unknown): ImpactSaved {
  const o = (value && typeof value === 'object' ? value : {}) as Record<string, unknown>;
  const out: ImpactSaved = { ...EMPTY_IMPACT };
  for (const k of Object.keys(EMPTY_IMPACT) as Array<keyof ImpactSaved>) {
    if (k !== 'v' && typeof o[k] === 'string') (out[k] as string) = (o[k] as string).slice(0, 24);
  }
  if (!CURRENCIES.includes(out.currency as (typeof CURRENCIES)[number])) out.currency = EMPTY_IMPACT.currency;
  return out;
}

/** `my-state` key of a pipeline (or of the experiment of a run outside one). */
export function impactKey(pipelineId: string | null | undefined, experimentId: string | null | undefined): string | null {
  const id = pipelineId || experimentId;
  return id ? `impact:${id.replace(/[^A-Za-z0-9_-]/g, '_').slice(0, 40)}` : null;
}

const SAVE_DELAY_MS = 800;

/** What was saved; `null` while loading, nothing when there is no project. */
export function useSavedImpact(projectId: string | null | undefined, key: string | null) {
  return useQuery({
    queryKey: ['impact-state', projectId, key],
    queryFn: async () => readSaved((await projectStateApi.get(projectId!, key!)).value),
    enabled: !!projectId && !!key,
    staleTime: 60_000,
    retry: false,
  });
}

export type SaveStatus = 'idle' | 'saving' | 'saved' | 'error';

/** The editable numbers: loads what was saved, saves a moment after each change. */
export function useImpactInputs(projectId: string | null | undefined, key: string | null) {
  const qc = useQueryClient();
  const saved = useSavedImpact(projectId, key);
  const [draft, setDraft] = useState<ImpactSaved>(EMPTY_IMPACT);
  const [status, setStatus] = useState<SaveStatus>('idle');
  const touched = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (saved.data && !touched.current) setDraft(saved.data);
  }, [saved.data]);
  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  const set = useCallback(
    (patch: Partial<ImpactSaved>) => {
      touched.current = true;
      setDraft((prev) => {
        const next = { ...prev, ...patch };
        if (timer.current) clearTimeout(timer.current);
        if (projectId && key) {
          timer.current = setTimeout(() => {
            setStatus('saving');
            projectStateApi
              .put(projectId, key, next)
              .then(() => {
                qc.setQueryData(['impact-state', projectId, key], next);
                setStatus('saved');
              })
              .catch(() => setStatus('error'));
          }, SAVE_DELAY_MS);
        }
        return next;
      });
    },
    [projectId, key, qc],
  );

  return { draft, set, status, loading: saved.isLoading };
}

/** Body of `PUT .../decision`: the typed numbers as the server wants them. */
export function valuesBody(s: ImpactSaved): DecisionValuesBody {
  const pct = s.successPct.trim() === '' ? 100 : parseAmount(s.successPct);
  const cap = parseAmount(s.capacity);
  return {
    cases: parseAmount(s.cases),
    value: parseAmount(s.value),
    act_cost: parseAmount(s.actCost),
    miss_cost: parseAmount(s.missCost),
    tn_value: parseAmount(s.tnValue),
    success_pct: Math.min(100, pct),
    capacity: cap > 0 ? cap : null,
  };
}
