import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type helpAccount from '@/i18n/locales/en/help/account.json';
import type helpAnalysis from '@/i18n/locales/en/help/analysis.json';
import type helpPlatform from '@/i18n/locales/en/help/platform.json';
import type helpCatalog from '@/i18n/locales/en/help/catalog.json';
import type helpAutoml from '@/i18n/locales/en/help/automl.json';
import type helpConnectors from '@/i18n/locales/en/help/connectors.json';
import type helpBidash from '@/i18n/locales/en/help/bidash.json';
import type helpBisem from '@/i18n/locales/en/help/bisem.json';
import type helpBidata from '@/i18n/locales/en/help/bidata.json';
import type helpData from '@/i18n/locales/en/help/data.json';
import type helpDeploy from '@/i18n/locales/en/help/deploy.json';
import type helpEntities from '@/i18n/locales/en/help/entities.json';
import type helpInbox from '@/i18n/locales/en/help/inbox.json';
import type helpOnboarding from '@/i18n/locales/en/help/onboarding.json';
import type helpRagops from '@/i18n/locales/en/help/ragops.json';
import type helpScience from '@/i18n/locales/en/help/science.json';
import type helpRuns from '@/i18n/locales/en/help/runs.json';
import type helpStudio from '@/i18n/locales/en/help/studio.json';
import type helpTerms from '@/i18n/locales/en/help/terms.json';
import type helpValreport from '@/i18n/locales/en/help/valreport.json';
import type helpTraining from '@/i18n/locales/en/help/training.json';
import type helpTransforms from '@/i18n/locales/en/help/transforms.json';
import type helpWorkspace from '@/i18n/locales/en/help/workspace.json';
import { InfoTooltip } from './InfoTooltip';

/** `<area>.<key>` of an entry in `i18n/locales/<lang>/help/<area>.json`. */
export type HelpId =
  | `terms.${Extract<keyof typeof helpTerms, string>}`
  | `bisem.${Extract<keyof typeof helpBisem, string>}`
  | `data.${Extract<keyof typeof helpData, string>}`
  | `connectors.${Extract<keyof typeof helpConnectors, string>}`
  | `studio.${Extract<keyof typeof helpStudio, string>}`
  | `ragops.${Extract<keyof typeof helpRagops, string>}`
  | `science.${Extract<keyof typeof helpScience, string>}`
  | `runs.${Extract<keyof typeof helpRuns, string>}`
  | `deploy.${Extract<keyof typeof helpDeploy, string>}`
  | `entities.${Extract<keyof typeof helpEntities, string>}`
  | `workspace.${Extract<keyof typeof helpWorkspace, string>}`
  | `valreport.${Extract<keyof typeof helpValreport, string>}`
  | `training.${Extract<keyof typeof helpTraining, string>}`
  | `automl.${Extract<keyof typeof helpAutoml, string>}`
  | `bidash.${Extract<keyof typeof helpBidash, string>}`
  | `bidata.${Extract<keyof typeof helpBidata, string>}`
  | `inbox.${Extract<keyof typeof helpInbox, string>}`
  | `onboarding.${Extract<keyof typeof helpOnboarding, string>}`
  | `account.${Extract<keyof typeof helpAccount, string>}`
  | `analysis.${Extract<keyof typeof helpAnalysis, string>}`
  | `platform.${Extract<keyof typeof helpPlatform, string>}`
  | `transforms.${Extract<keyof typeof helpTransforms, string>}`
  | `catalog.${Extract<keyof typeof helpCatalog, string>}`;

export interface HelpTipProps {
  /** Entry with `title`, `body` and optionally `example`. */
  id: HelpId;
  className?: string;
}

/**
 * The "?" next to a word or control: hover, focus or tap shows its definition.
 * Put it right after the visible label, never instead of it.
 */
export function HelpTip({ id, className }: HelpTipProps) {
  const { t } = useTranslation('help');
  // Keys are checked by `HelpId`; the entries' shape by HelpTip.test.
  const text = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const title = text(`${id}.title`);
  const example = text(`${id}.example`, { defaultValue: '' });
  return (
    <InfoTooltip label={text('about', { ns: 'common', defaultValue: 'About {{term}}', term: title })} className={className}>
      <strong className="block font-semibold text-ink-900 dark:text-ink-50">{title}</strong>
      <span className="mt-1 block">{text(`${id}.body`)}</span>
      {example ? <span className="mt-1.5 block text-ink-500 dark:text-ink-400">{example}</span> : null}
    </InfoTooltip>
  );
}

/** A label with its "?" kept on the same line. */
export function WithHelp({ id, children }: { id: HelpId; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1">
      {children}
      <HelpTip id={id} />
    </span>
  );
}
