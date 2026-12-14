/**
 * "What to do next" under an empty state: the person's next guided step (from real
 * progress), where it leads, the lesson that teaches it and, when nothing was loaded yet,
 * the persona's sample pack. Renders nothing until the person said what they do.
 */
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { ExternalLink, Sparkles } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { usePersonaOnboarding } from '@/components/onboarding/useOnboarding';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { learnUrl } from '@/onboarding/learn';
import { PERSONA_ONBOARDING } from '@/onboarding/personaConfig';
import { usePersonas } from '@/state/uiState';

export function EmptyNext({ wsId }: { wsId: string | undefined }) {
  const { t, i18n } = useTranslation('onboarding');
  const { personas } = usePersonas();
  const persona = personas[0];
  const { canWrite } = useWorkspaceAccess(wsId);
  const { progress, pack } = usePersonaOnboarding(wsId, persona, canWrite);
  if (!wsId || !persona || !progress || !canWrite || progress.complete) return null;

  const step = PERSONA_ONBOARDING[persona].steps.find((s) => s.key === progress.next_step);
  if (!step) return null;
  const to = step.to({ w: `/workspaces/${wsId}`, refs: progress.refs });
  const title = t(`personas.${persona}.steps.${step.key}.title` as 'personas.de.steps.source.title');

  return (
    <div data-testid="empty-next" className="mt-4 space-y-2 border-t border-ink-100 pt-3 text-left text-xs dark:border-ink-800">
      <p className="flex items-center gap-1 font-semibold uppercase tracking-wide text-ink-500">
        {t('empty.title')}
        <HelpTip id={step.help} />
      </p>
      <p className="text-sm text-ink-800 dark:text-ink-100">{t('empty.step', { step: title })}</p>
      <div className="flex flex-wrap items-center gap-3">
        <Link to={to} className="font-medium text-accent-700 hover:underline dark:text-accent-400">
          {t('empty.open')}
        </Link>
        <a
          href={learnUrl(step.learn, i18n.language)}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-0.5 font-medium text-accent-700 hover:underline dark:text-accent-400"
        >
          {t('empty.learn')}
          <ExternalLink size={11} aria-hidden />
        </a>
        {progress.sample_pack ? null : (
          <Button variant="ghost" icon={Sparkles} disabled={pack.isPending} onClick={() => pack.mutate()}>
            {pack.isPending ? t('empty.loading') : t('empty.load')}
          </Button>
        )}
      </div>
      {pack.error ? (
        <p role="alert" className="text-danger-600">
          {t('empty.loadError', { error: errorMessage(pack.error) })}
        </p>
      ) : null}
    </div>
  );
}
