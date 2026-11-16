/**
 * Theme and language pickers, shared by the user menu and /account.
 */
import { Monitor, Moon, Sun } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { SegmentedControl, type SegmentedOption } from '@/components/ui/SegmentedControl';
import { SUPPORTED_LANGUAGES, currentLanguage, setLanguage, type Language } from '@/i18n';
import { useUIPrefs, type Theme } from '@/state/uiPrefs';

const THEME_ICONS = { light: Sun, dark: Moon, system: Monitor } as const;

export function ThemePicker({ showLabels = false }: { showLabels?: boolean } = {}) {
  const { t } = useTranslation();
  const theme = useUIPrefs((s) => s.theme);
  const setTheme = useUIPrefs((s) => s.setTheme);
  const options: SegmentedOption<Theme>[] = (['light', 'dark', 'system'] as const).map((value) => {
    const Icon = THEME_ICONS[value];
    const name = t(`theme.${value}`);
    return { value, label: showLabels ? (
        <span className="inline-flex items-center justify-center gap-1.5">
          <Icon size={14} aria-hidden />
          {name}
        </span>
      ) : (
        <Icon size={14} aria-hidden className="mx-auto" />
      ), title: name, ariaLabel: name };
  });
  return <SegmentedControl<Theme> aria-label={t('theme.label')} options={options} value={theme} onChange={setTheme} />;
}

/**
 * Language names are endonyms ("English", "Español") in every catalogue so a
 * user can always find their own language.
 */
export function LanguagePicker() {
  // useTranslation re-renders this component on a language switch.
  const { t } = useTranslation();
  const value = currentLanguage();
  const options: SegmentedOption<Language>[] = SUPPORTED_LANGUAGES.map((lng) => ({
    value: lng,
    label: t(`language.${lng}`),
  }));
  return (
    <SegmentedControl<Language>
      aria-label={t('language.label')}
      options={options}
      value={value}
      onChange={(lng) => void setLanguage(lng)}
    />
  );
}
