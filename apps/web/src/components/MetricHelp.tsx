import { HelpTip } from '@/components/ui/HelpTip';
import { metricHelpId } from './MetricHelp.helpers';

/** The "?" for a metric column or tile; nothing for metrics we have no definition for. */
export function MetricHelp({ metric }: { metric: string }) {
  const id = metricHelpId(metric);
  return id ? <HelpTip id={id} /> : null;
}
