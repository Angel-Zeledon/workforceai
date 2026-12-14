/**
 * Page of an area whose feature arrives with an in-flight branch
 * (`nav/areas.ts`): what it will do, who it is for, and what to use today.
 * Its route, nav item, breadcrumb and title are already final, so the branch
 * only swaps this element in `App.tsx`.
 */
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';
import { ArrowRight, Clock } from 'lucide-react';
import { HelpTip } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { AREAS, type PlaceholderArea } from '@/nav/areas';
import { PERSONA_PRESETS } from '@/nav/personas';

export function AreaPlaceholder({ area }: { area: PlaceholderArea }) {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('nav');
  const def = AREAS[area];
  const title = t(`sections.${def.section}` as 'sections.home');
  return (
    <div className="space-y-5" data-testid={`area-placeholder-${area}`}>
      <PageHeader
        title={title}
        status={
          <span className="inline-flex items-center gap-1 rounded-full bg-ink-100 px-2 py-0.5 text-xs font-medium text-ink-600 dark:bg-ink-800 dark:text-ink-300">
            <Clock size={12} aria-hidden />
            {t('areas.soonLong')}
            <HelpTip id="workspace.comingArea" />
          </span>
        }
      />
      <div className="card space-y-4">
        <p className="text-sm text-ink-700 dark:text-ink-200">{t(`areas.bodies.${area}`)}</p>
        <p className="text-xs text-ink-500 dark:text-ink-400">{t('areas.intro')}</p>
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs font-medium text-ink-500 dark:text-ink-400">{t('areas.forWhom')}</span>
          {def.personas.map((p) => {
            const Icon = PERSONA_PRESETS[p].icon;
            return (
              <span
                key={p}
                className="inline-flex items-center gap-1 rounded-full border border-ink-200 px-2 py-0.5 text-xs text-ink-600 dark:border-ink-800 dark:text-ink-300"
              >
                <Icon size={12} aria-hidden />
                {t(`personas.names.${p}`)}
              </span>
            );
          })}
        </div>
      </div>
      {def.meanwhile.length > 0 && (
        <section className="card space-y-2" aria-label={t('areas.meanwhile')}>
          <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('areas.meanwhile')}</h2>
          <ul className="space-y-1">
            {def.meanwhile.map((m) => (
              <li key={m.to}>
                <Link
                  to={`/workspaces/${wsId}${m.to}`}
                  className="inline-flex items-center gap-1.5 text-sm font-medium text-accent-700 hover:underline dark:text-accent-400"
                >
                  <ArrowRight size={14} aria-hidden />
                  {t(`sections.${m.label}` as 'sections.home')}
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
