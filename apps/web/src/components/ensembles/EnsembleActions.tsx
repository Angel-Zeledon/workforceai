/**
 * Blend / Stack from the results leaderboard: a sticky action bar shown once
 * two or more models are selected, and the dialog that picks the blend method
 * or stacking meta-learner. Every choice offered comes from the server's
 * ensemble options; the server re-validates the request.
 */

import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { Blend, Download, GitCompare, Layers, X } from 'lucide-react';
import { runsApi } from '@/api/endpoints';
import type { EnsembleKind, EnsembleOptions } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { blendMethodText, ensembleErrorMessage } from './ensembleText';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import {
  buildEnsemblePayload,
  defaultBlendMethod,
  softVotingBlocker,
  type EnsembleMember,
} from './ensembles.helpers';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';

export function EnsembleActionBar({
  count,
  onCombine,
  combineBlocked,
  onClear,
  onCompare,
  onDownload,
  downloading = false,
}: {
  count: number;
  /** Opens the Blend / Stack chooser (`CombineDialog`); left out when it is not available here. */
  onCombine?: () => void;
  /** Why the picked models cannot be combined. */
  combineBlocked?: string | null;
  onClear: () => void;
  /** Set when exactly two models are picked: opens the run's Compare tab. */
  onCompare?: () => void;
  /** Downloads the picked models as one zip. */
  onDownload?: () => void;
  downloading?: boolean;
}) {
  const { t } = useTranslation('runs');
  return (
    <div
      role="region"
      aria-label={t('ensembles.barAria')}
      className="sticky bottom-4 z-20 flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-[#ececef] bg-white/95 px-4 py-3 shadow-[0_8px_24px_rgba(9,9,11,0.12)] backdrop-blur dark:border-ink-700 dark:bg-ink-900/95"
    >
      <span className="text-[13px] text-ink-700 dark:text-ink-200">
        <Trans
          t={t}
          i18nKey="ensembles.selectedRich"
          count={count}
          values={{ n: count }}
          components={{ b: <span className="font-semibold text-ink-900 dark:text-ink-50" /> }}
        />
      </span>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="ghost" icon={X} onClick={onClear}>
          {t('ensembles.clear')}
        </Button>
        {onCompare && (
          <Button icon={GitCompare} onClick={onCompare}>
            {t('runPage.compareSelected')}
          </Button>
        )}
        {onDownload && (
          <Button icon={Download} onClick={onDownload} disabled={downloading}>
            {downloading ? t('downloads.downloading') : t('downloads.selected', { n: count })}
          </Button>
        )}
        {onCombine && (
          <span title={combineBlocked ?? undefined}>
            <Button
              variant="primary"
              icon={Blend}
              onClick={onCombine}
              disabled={!!combineBlocked}
              aria-describedby={combineBlocked ? 'combine-why' : undefined}
            >
              {t('ensembles.combine')}
            </Button>
            {combineBlocked && (
              <span id="combine-why" className="sr-only">
                {combineBlocked}
              </span>
            )}
          </span>
        )}
      </div>
    </div>
  );
}

/** "Combine...": one entry point that lets the user pick Blend or Stack. */
export function CombineDialog({
  open,
  onClose,
  onChoose,
}: {
  open: boolean;
  onClose: () => void;
  onChoose: (kind: EnsembleKind) => void;
}) {
  const { t } = useTranslation('runs');
  const choices = [
    { kind: 'blend', icon: Blend, title: 'ensembles.blendTitle', body: 'ensembles.combineBlendBody' },
    { kind: 'stack', icon: Layers, title: 'ensembles.stackTitle', body: 'ensembles.combineStackBody' },
  ] as const;
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('ensembles.combineTitle')}
      description={t('ensembles.combineDescription')}
      size="sm"
    >
      <ul className="space-y-2">
        {choices.map(({ kind, icon: Icon, title, body }) => (
          <li key={kind}>
            <button
              type="button"
              onClick={() => onChoose(kind)}
              className="flex w-full items-start gap-3 rounded-[10px] border border-ink-200 p-3 text-left hover:bg-ink-50 dark:border-ink-700 dark:hover:bg-ink-800"
            >
              <Icon className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden />
              <span>
                <span className="block text-[13px] font-semibold text-ink-900 dark:text-ink-50">{t(title)}</span>
                <span className="block text-[12px] text-ink-500 dark:text-ink-400">{t(body)}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Dialog>
  );
}

const COPY = {
  blend: {
    title: 'ensembles.blendTitle',
    description: 'ensembles.blendDescription',
    submit: 'ensembles.blendSubmit',
  },
  stack: {
    title: 'ensembles.stackTitle',
    description: 'ensembles.stackDescription',
    submit: 'ensembles.stackSubmit',
  },
} as const satisfies Record<EnsembleKind, { title: string; description: string; submit: string }>;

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
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  // The parent mounts a fresh dialog per opening, so initial state is the reset.
  const [method, setMethod] = useState(() => defaultBlendMethod(options, members));
  const [metaLearner, setMetaLearner] = useState(() => options.meta_learners[0]?.id ?? '');

  const lacking = softVotingBlocker(options, members);
  const softBlocker = lacking
    ? t('ensembles.softBlocked', { count: lacking.length, names: lacking.join(', ') })
    : null;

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
      title={t(copy.title)}
      description={t(copy.description)}
      footer={
        <>
          <Button onClick={onClose} disabled={create.isPending}>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button
            variant="primary"
            icon={kind === 'blend' ? Blend : Layers}
            disabled={!canSubmit}
            onClick={() => create.mutate()}
          >
            {create.isPending ? t('ensembles.starting') : t(copy.submit)}
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <div>
          <p className="mb-2 text-[12px] font-medium text-ink-500 dark:text-ink-400">
            {t('ensembles.selected', { count: members.length })}
          </p>
          <ul className="flex flex-wrap gap-1.5" aria-label={t('ensembles.selectedAria')}>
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
              <WithHelp id="runs.blend">{t('ensembles.method')}</WithHelp>
            </p>
            {options.blend_methods.length > 1 ? (
              <SegmentedControl<string>
                aria-label={t('ensembles.methodAria')}
                value={method}
                onChange={setMethod}
                options={options.blend_methods.map((m) => {
                  const text = blendMethodText(t, m);
                  return {
                    value: m.id,
                    label: text.label,
                    disabled: m.id === 'soft' && !!softBlocker,
                    title: m.id === 'soft' && softBlocker ? softBlocker : text.description,
                  };
                })}
              />
            ) : (
              <p className="text-[13px] text-ink-800 dark:text-ink-100">{chosenMethod && blendMethodText(t, chosenMethod).label}</p>
            )}
            {chosenMethod && (
              <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{blendMethodText(t, chosenMethod).description}</p>
            )}
            {softBlocker && options.blend_methods.some((m) => m.id === 'soft') && (
              <p className="text-[12.5px] text-amber-700 dark:text-amber-400">{softBlocker}</p>
            )}
          </div>
        ) : (
          <div className="space-y-2">
            <div className="flex items-center gap-1">
              <label
                htmlFor="stack-meta-learner"
                className="block text-[13px] font-medium text-ink-900 dark:text-ink-50"
              >
                {t('ensembles.metaLearner')}
              </label>
              <HelpTip id="runs.metaLearner" />
            </div>
            <Select
              id="stack-meta-learner"
              value={metaLearner}
              onChange={setMetaLearner}
              options={options.meta_learners.map((m) => ({
                value: m.id,
                label: m.name,
              }))}
            />
            <p className="text-[12.5px] text-ink-500 dark:text-ink-400">
              {t('ensembles.metaLearnerHint')}
            </p>
          </div>
        )}

        {create.isError && (
          <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
            {ensembleErrorMessage(t, create.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}
