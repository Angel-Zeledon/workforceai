import { useTranslation } from 'react-i18next';

/** "target_leakage_suspected" -> "target leakage suspected" (unknown flags). */
function humanize(flag: string): string {
  return flag.replace(/_/g, ' ').trim();
}

/**
 * Risk flags an LLM consultation returned, as warning pills. Known flag ids
 * are translated (`common:aiAdvisor.flags.<id>`); unknown ones are shown
 * readable, never as a raw snake_case id.
 */
export function RiskFlagPills({ flags }: { flags: readonly string[] }) {
  const { t, i18n } = useTranslation('common');
  return (
    <ul className="flex flex-wrap gap-1.5">
      {flags.map((flag) => {
        const key = `aiAdvisor.flags.${flag}`;
        const label = i18n.exists(`common:${key}`) ? t(key as never) : humanize(flag);
        return (
          <li
            key={flag}
            className="inline-flex items-center rounded-full border border-warn-500/40 bg-warn-50 px-2 py-0.5 text-xs text-warn-700 dark:border-warn-500/40 dark:bg-warn-500/15 dark:text-warn-400"
            data-i18n-ignore
          >
            {label}
          </li>
        );
      })}
    </ul>
  );
}
