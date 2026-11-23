import type { LLMAdvice } from '@/api/types';

export type DeploymentVerdict = 'approve' | 'caveats' | 'block';
export type DriftVerdict = 'retrain' | 'investigate' | 'monitor' | 'no_action';
export type LlmVerdict = DeploymentVerdict | DriftVerdict;

const DEPLOYMENT: readonly DeploymentVerdict[] = ['approve', 'caveats', 'block'];
const DRIFT: readonly DriftVerdict[] = ['retrain', 'investigate', 'monitor', 'no_action'];

/** Prefixes older consultations (stored before the `verdict` code) started with. */
const LEGACY_DEPLOYMENT: ReadonlyArray<[string, DeploymentVerdict]> = [
  ['APPROVE WITH CAVEATS', 'caveats'],
  ['DO NOT DEPLOY', 'block'],
  ['APPROVE', 'approve'],
];
const LEGACY_DRIFT: ReadonlyArray<[string, DriftVerdict]> = [
  ['RETRAIN', 'retrain'],
  ['INVESTIGATE', 'investigate'],
  ['MONITOR', 'monitor'],
  ['NO ACTION', 'no_action'],
];

function pick<T extends string>(
  advice: LLMAdvice | undefined,
  allowed: readonly T[],
  legacy: ReadonlyArray<[string, T]>,
): T | null {
  if (!advice) return null;
  const code = (advice.verdict ?? '').trim().toLowerCase();
  const hit = allowed.find((v) => v === code);
  if (hit) return hit;
  const head = (advice.suggested_action ?? '').trim().toUpperCase();
  return legacy.find(([prefix]) => head.startsWith(prefix))?.[1] ?? null;
}

/** The deployment-review verdict code (from the API, else the legacy English prefix). */
export function deploymentVerdict(advice: LLMAdvice | undefined): DeploymentVerdict | null {
  return pick(advice, DEPLOYMENT, LEGACY_DEPLOYMENT);
}

/** The drift-analysis verdict code (from the API, else the legacy English prefix). */
export function driftVerdict(advice: LLMAdvice | undefined): DriftVerdict | null {
  return pick(advice, DRIFT, LEGACY_DRIFT);
}

export const VERDICT_TONE: Record<LlmVerdict, string> = {
  approve: 'text-success-700 dark:text-success-400',
  caveats: 'text-warn-700 dark:text-warn-400',
  block: 'text-danger-700 dark:text-danger-400',
  retrain: 'text-danger-700 dark:text-danger-400',
  investigate: 'text-warn-700 dark:text-warn-400',
  monitor: 'text-ink-700 dark:text-ink-200',
  no_action: 'text-success-700 dark:text-success-400',
};

export const VERDICT_FALLBACK_TONE = 'text-ink-900 dark:text-ink-100';
