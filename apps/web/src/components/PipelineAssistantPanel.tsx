/**
 * LLM pipeline assistant on the Transforms step of the Pipeline Studio.
 *
 * "Suggest a pipeline" calls `POST /llm/suggest-pipeline`, which sends the
 * dataset *profile* (never rows) to the workspace's LLM provider and returns
 * a persisted, catalogue-validated consultation. The panel shows it as a diff
 * against the editor state. Accept hands the new steps + model selection up
 * to `PipelineStudio` (local edit state only: nothing is saved or run until
 * the user does it); Reject discards it. Both decisions are recorded on the
 * consultation for audit.
 *
 * Rendered only when the workspace has an enabled provider with a key.
 */

import { useId, useMemo, useState, type ReactNode } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronRight,
  Equal,
  Minus,
  Plus,
  RefreshCw,
  Sparkles,
  Wand2,
  X,
} from 'lucide-react';
import { llmApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import {
  applySuggestion,
  currentAlgorithmIds,
  diffAlgorithms,
  diffSteps,
  readSuggestion,
  type DiffKind,
} from './PipelineAssistant.helpers';
import type {
  LLMConsultationRead,
  ModelSelection,
  PipelineSpecStep,
  StepCard,
} from '@/api/types';

export interface PipelineAssistantPanelProps {
  workspaceId: string;
  /** The persisted spec version the profile is read from. */
  pipelineSpecId: string;
  steps: PipelineSpecStep[];
  modelSelection: ModelSelection;
  catalogById: Map<string, StepCard>;
  /** Algorithm display names; ids are shown when a name is missing. */
  models: { id: string; name: string }[];
  /** Replace the editor state with the accepted suggestion (not persisted). */
  onApply: (next: { steps: PipelineSpecStep[]; modelSelection: ModelSelection }) => void;
  disabled?: boolean;
  className?: string;
}

const MARK: Record<DiffKind, { icon: typeof Plus; label: string; iconCls: string; rowCls: string }> = {
  added: {
    icon: Plus,
    label: 'Added',
    iconCls: 'text-success-600 dark:text-success-500',
    rowCls: 'bg-success-50 dark:bg-success-500/10',
  },
  removed: {
    icon: Minus,
    label: 'Removed',
    iconCls: 'text-danger-600 dark:text-danger-500',
    rowCls: 'bg-danger-50 dark:bg-danger-500/10',
  },
  kept: { icon: Equal, label: 'Unchanged', iconCls: 'text-ink-400', rowCls: '' },
};

export function PipelineAssistantPanel({
  workspaceId,
  pipelineSpecId,
  steps,
  modelSelection,
  catalogById,
  models,
  onApply,
  disabled,
  className = '',
}: PipelineAssistantPanelProps) {
  const bodyId = useId();
  const [open, setOpen] = useState(true);
  const [consultation, setConsultation] = useState<LLMConsultationRead | null>(null);
  const [decision, setDecision] = useState<'accepted' | 'rejected' | null>(null);

  const settings = useQuery({
    queryKey: ['workspaces', workspaceId, 'llm', 'settings'],
    queryFn: () => llmApi.getSettings(workspaceId),
    enabled: !!workspaceId,
    staleTime: 60 * 1000,
  });

  const suggest = useMutation({
    mutationFn: () => llmApi.suggestPipeline({ pipeline_spec_id: pipelineSpecId }),
    onSuccess: (c) => {
      setConsultation(c);
      setDecision(null);
      setOpen(true);
    },
  });

  // Audit only: a failed record must not undo what the user already decided.
  const record = useMutation({
    mutationFn: (vars: { id: string; decision: 'accepted' | 'rejected' }) =>
      llmApi.recordDecision(vars.id, vars.decision),
  });

  const suggestion = useMemo(() => readSuggestion(consultation), [consultation]);
  const stepRows = useMemo(() => diffSteps(steps, suggestion.steps), [steps, suggestion.steps]);
  const algoRows = useMemo(
    () => diffAlgorithms(currentAlgorithmIds(modelSelection), suggestion.algorithms),
    [modelSelection, suggestion.algorithms],
  );

  const s = settings.data;
  if (!s || !s.enabled || !s.has_api_key) return null;

  const advice = consultation?.response_json;
  const flags = advice?.risk_flags ?? [];
  const empty = suggestion.steps.length === 0 && suggestion.algorithms.length === 0;
  const changed =
    stepRows.some((r) => r.kind !== 'kept') ||
    (suggestion.algorithms.length > 0 && algoRows.some((r) => r.kind !== 'kept'));

  function decide(d: 'accepted' | 'rejected') {
    if (!consultation) return;
    if (d === 'accepted') onApply(applySuggestion(steps, modelSelection, suggestion));
    setDecision(d);
    record.mutate({ id: consultation.id, decision: d });
  }

  const header = (
    <>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={bodyId}
        onClick={() => setOpen((o) => !o)}
        className="flex min-w-0 flex-1 items-center gap-2 rounded-md text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500"
      >
        {open ? (
          <ChevronDown className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
        ) : (
          <ChevronRight className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
        )}
        <Sparkles className="h-4 w-4 shrink-0 text-accent-600 dark:text-accent-400" aria-hidden />
        <span>Pipeline assistant</span>
      </button>
      <InfoTooltip label="About the pipeline assistant">
        Sends this dataset&rsquo;s profile to your workspace&rsquo;s LLM provider: column names
        (long ones shortened), types, missing values, cardinality and the average / spread of
        numeric columns with many distinct values. It never sends rows, individual values,
        minimums or maximums, or statistics of constant, few-valued, sparse or ID-like integer and text columns.
        The suggestion is checked against the real step and algorithm catalogues, and nothing
        changes until you accept it.
      </InfoTooltip>
      <Button
        icon={Wand2}
        className="!px-2.5 !py-1 !text-xs"
        disabled={disabled || suggest.isPending || !pipelineSpecId}
        onClick={() => suggest.mutate()}
      >
        {suggest.isPending ? 'Suggesting…' : consultation ? 'Suggest again' : 'Suggest a pipeline'}
      </Button>
    </>
  );

  return (
    <Card header={header} className={className}>
      <div data-testid="pipeline-assistant" id={bodyId} hidden={!open} className="space-y-3">
        {suggest.isPending ? (
          <p className="text-sm text-ink-500">
            Asking {s.model_name} for a pipeline&hellip;
          </p>
        ) : suggest.error ? (
          <div className="space-y-2">
            <p className="error">Could not get a suggestion: {errorMessage(suggest.error)}</p>
            <Button icon={RefreshCw} onClick={() => suggest.mutate()}>
              Retry
            </Button>
          </div>
        ) : !consultation ? (
          <p className="text-sm text-ink-500">
            Get suggested transform steps and algorithms for this dataset. You review the
            changes as a diff before anything is applied.
          </p>
        ) : consultation.error ? (
          <div className="space-y-2">
            <p className="error">The LLM provider failed: {consultation.error}</p>
            <Button icon={RefreshCw} onClick={() => suggest.mutate()}>
              Retry
            </Button>
          </div>
        ) : (
          <>
            {advice?.reasoning_summary && (
              <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-ink-700 dark:text-ink-300">
                {advice.reasoning_summary}
              </p>
            )}
            {advice?.suggested_action && (
              <p className="text-xs font-medium text-ink-900 dark:text-ink-50">
                {advice.suggested_action}
              </p>
            )}
            {flags.length > 0 && (
              <ul aria-label="Risk flags" className="flex flex-wrap gap-1">
                {flags.map((f) => (
                  <li key={f} className="pill-warn inline-flex items-center gap-1 text-[10px]">
                    <AlertTriangle className="h-3 w-3" aria-hidden />
                    <span className="font-mono">{f}</span>
                  </li>
                ))}
              </ul>
            )}

            {empty ? (
              <p className="text-sm text-ink-500">
                No usable suggestion: every proposed step and algorithm failed validation.
              </p>
            ) : (
              <div className="max-h-64 space-y-3 overflow-y-auto pr-1">
                <DiffSection title="Steps">
                  {stepRows.length === 0 ? (
                    <p className="text-[11px] italic text-ink-500">No steps.</p>
                  ) : (
                    stepRows.map((r, i) => (
                      <DiffLine key={`${r.kind}-${r.item.id}-${i}`} kind={r.kind}>
                        <span className="font-medium">
                          {catalogById.get(r.item.type)?.name ?? r.item.type}
                        </span>
                        {r.item.columns.length > 0 && (
                          <span className="ml-1.5 font-mono text-[10px] text-ink-500">
                            {r.item.columns.join(', ')}
                          </span>
                        )}
                        {Object.keys(r.item.params).length > 0 && (
                          <span className="ml-1.5 font-mono text-[10px] text-ink-400">
                            {Object.entries(r.item.params)
                              .map(([k, v]) => `${k}=${JSON.stringify(v)}`)
                              .join(' ')}
                          </span>
                        )}
                      </DiffLine>
                    ))
                  )}
                </DiffSection>
                <DiffSection title="Algorithms">
                  {suggestion.algorithms.length === 0 ? (
                    <p className="text-[11px] italic text-ink-500">
                      No algorithms suggested; the current selection is kept.
                    </p>
                  ) : (
                    algoRows.map((r) => (
                      <DiffLine key={`${r.kind}-${r.item}`} kind={r.kind}>
                        <span className="font-medium">
                          {models.find((m) => m.id === r.item)?.name ?? r.item}
                        </span>
                        <span className="ml-1.5 font-mono text-[10px] text-ink-400">{r.item}</span>
                      </DiffLine>
                    ))
                  )}
                </DiffSection>
              </div>
            )}

            {decision ? (
              <p role="status" className="text-xs text-ink-500">
                {decision === 'accepted'
                  ? 'Applied to the editor. Save to keep it as a new version.'
                  : 'Suggestion rejected. Nothing was changed.'}
              </p>
            ) : (
              !empty && (
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant="primary"
                    icon={Check}
                    className="!px-2.5 !py-1 !text-xs"
                    disabled={disabled || !changed}
                    onClick={() => decide('accepted')}
                  >
                    Accept
                  </Button>
                  <Button
                    variant="ghost"
                    icon={X}
                    className="!px-2.5 !py-1 !text-xs"
                    disabled={disabled}
                    onClick={() => decide('rejected')}
                  >
                    Reject
                  </Button>
                  {!changed && (
                    <span className="text-[11px] text-ink-500">Matches the current pipeline.</span>
                  )}
                  <span className="ml-auto font-mono text-[10px] text-ink-400">
                    {consultation.model_name}
                  </span>
                </div>
              )
            )}
          </>
        )}
      </div>
    </Card>
  );
}

function DiffSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <p className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-ink-500">
        {title}
      </p>
      <ul className="space-y-0.5">{children}</ul>
    </div>
  );
}

function DiffLine({ kind, children }: { kind: DiffKind; children: ReactNode }) {
  const m = MARK[kind];
  const Icon = m.icon;
  return (
    <li
      data-diff={kind}
      className={`flex items-start gap-1.5 rounded-md px-1.5 py-1 text-xs text-ink-800 dark:text-ink-200 ${m.rowCls}`}
    >
      <Icon className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${m.iconCls}`} aria-label={m.label} />
      <span className={`min-w-0 break-words ${kind === 'removed' ? 'line-through decoration-1' : ''}`}>
        {children}
      </span>
    </li>
  );
}
