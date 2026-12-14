import { useTranslation } from 'react-i18next';
import { LIGHT_PILL } from './valreportFormat';
import type { Light } from './valreportTypes';

export function LightPill({ light }: { light: Light }) {
  const { t } = useTranslation('valreport');
  return <span className={LIGHT_PILL[light]}>{t(`light.${light}`)}</span>;
}
