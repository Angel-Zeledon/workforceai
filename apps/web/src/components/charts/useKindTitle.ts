import { useTranslation } from 'react-i18next';
import { plotTitleKey } from '@/pages/plotTitles';

/** Display title of a chart kind in the interface language (the id when unknown). */
export function useKindTitle() {
  const { t } = useTranslation('runs');
  return (kind: string) => {
    const key = plotTitleKey(kind);
    return key ? t(key) : kind;
  };
}
