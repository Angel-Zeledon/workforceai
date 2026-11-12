/**
 * Blend / Stack from the results leaderboard: a sticky action bar shown once
 * two or more models are selected, and the dialog that picks the blend method
 * or stacking meta-learner. Every choice offered comes from the server's
 * ensemble options; the server re-validates the request.
 */

import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Blend, Layers, X } from 'lucide-react';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { EnsembleKind, EnsembleOptions } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import {
  buildEnsemblePayload,
  defaultBlendMethod,
  softVotingBlocker,
  type EnsembleMember,
} from './ensembles.helpers';

export function EnsembleActionBar({
  count,
  onBlend,
  onStack,
  onClear,
}: {
  count: number;
  onBlend: () => void;
  onStack: () => void;
  onClear: () => void;
}) {
  return (
    <div
      role="region"
      aria-label="Ensemble actions"
      className="sticky bottom-4 z-20 flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-[#ececef] bg-white/95 px-4 py-3 shadow-[0_8px_24px_rgba(9,9,11,0.12)] backdrop-blur dark:border-ink-700 dark:bg-ink-900/95"
    >
      <span className="text-[13px] text-ink-700 dark:text-ink-200">
        <span className="font-semibold text-ink-900 dark:text-ink-50">{count}</span> models selected
      </span>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="ghost" icon={X} onClick={onClear}>
          Clear
        </Button>
        <Button icon={Layers} onClick={onStack}>
          Stack
        </Button>
        <Button variant="primary" icon={Blend} onClick={onBlend}>
          Blend
        </Button>
      </div>
    </div>
  );
}

const COPY: Record<EnsembleKind, { title: string; description: string; submit: string }> = {
  blend: {
    title: 'Blend models',
    description:
      'Combine the selected models into one that votes or averages their predictions. It trains as a new model in this run.',
    submit: 'Start blend',
  },
  stack: {
    title: 'Stack models',
    description:
      'Train a meta-learner on the cross-validated predictions of the selected models. It trains as a new model in this run.',
    submit: 'Start stack',
  },
};

export function EnsembleDialog({
  open,
  kind,
  runId,
  options,
  members,
  onClose,
  onCreated,
}: {
  open: boolean;
  kind: EnsembleKind;
  runId: string;
  options: EnsembleOptions;
  members: EnsembleMember[];
  onClose: () => void;
  onCreated: () => void;
}) {
  const qc = useQueryClient();
  // The parent mounts a fresh dialog per opening, so initial state is the reset.
  const [method, setMethod] = useState(() => defaultBlendMethod(options, members));
  const [metaLearner, setMetaLearner] = useState(() => options.meta_learners[0]?.id ?? '');

  const softBlocker = softVotingBlocker(options, members);

  const create = useMutation({
    mutationFn: () =>
      runsApi.createEnsemble(runId, buildEnsemblePayload(kind, members, { method, metaLearner })),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['runs', runId, 'trials'] }),
        // The new trial needs its own eligibility row (nested ensembles: no).
        qc.invalidateQueries({ queryKey: ['runs', runId, 'ensemble-options'] }),
      ]);
      onCreated();
    },
  });

  const copy = COPY[kind];
  const chosenMethod = options.blend_methods.find((m) => m.id === method);
  const canSubmit =
    !create.isPending &&
    (kind === 'blend' ? !!method && !(method === 'soft' && softBlocker) : !!metaLearner);

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={copy.title}
      description={copy.description}
      footer={
        <>
          <Button onClick={onClose} disabled={create.isPending}>
            Cancel
          </Button>
          <Button
            variant="primary"
            icon={kind === 'blend' ? Blend : Layers}
            disabled={!canSubmit}
            onClick={() => create.mutate()}
          >
            {create.isPending ? 'Starting…' : copy.submit}
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <div>
          <p className="mb-2 text-[12px] font-medium text-ink-500">
            {members.length} models selected
          </p>
          <ul className="flex flex-wrap gap-1.5" aria-label="Selected models">
            {members.map((m) => (
              <li
                key={m.id}
                className="rounded-[8px] border border-[#ececef] bg-ink-50 px-2 py-1 text-[12.5px] text-ink-800 dark:border-ink-700 dark:bg-ink-800 dark:text-ink-100"
              >
                {m.name}
              </li>
            ))}
          </ul>
        </div>

        {kind === 'blend' ? (
          <div className="space-y-2">
            <p
              id="blend-method-label"
              className="text-[13px] font-medium text-ink-900 dark:text-ink-50"
            >
              Method
            </p>
            {options.blend_methods.length > 1 ? (
              <SegmentedControl<string>
                aria-label="Blend method"
                value={method}
                onChange={setMethod}
                options={options.blend_methods.map((m) => ({
                  value: m.id,
                  label: m.label,
                  disabled: m.id === 'soft' && !!softBlocker,
                  title: m.id === 'soft' && softBlocker ? softBlocker : m.description,
                }))}
              />
            ) : (
              <p className="text-[13px] text-ink-800 dark:text-ink-100">{chosenMethod?.label}</p>
            )}
            {chosenMethod && (
              <p className="text-[12.5px] text-ink-500">{chosenMethod.description}</p>
            )}
            {softBlocker && options.blend_methods.some((m) => m.id === 'soft') && (
              <p className="text-[12.5px] text-amber-700 dark:text-amber-400">{softBlocker}</p>
            )}
          </div>
        ) : (
          <div className="space-y-2">
            <label
              htmlFor="stack-meta-learner"
              className="block text-[13px] font-medium text-ink-900 dark:text-ink-50"
            >
              Meta-learner
            </label>
            <Select
              id="stack-meta-learner"
              value={metaLearner}
              onChange={setMetaLearner}
              options={options.meta_learners.map((m) => ({
                value: m.id,
                label: m.name,
              }))}
            />
            <p className="text-[12.5px] text-ink-500">
              The meta-learner learns how much to trust each selected model.
            </p>
          </div>
        )}

        {create.isError && (
          <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
            {errorMessage(create.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}
