import type { PivotColumn } from '@/api/pivot';
import type { SelectOption } from '@/components/ui/Select';

export function columnOptions(columns: PivotColumn[], kinds?: string[]): SelectOption[] {
  return columns.filter((c) => !kinds || kinds.includes(c.kind)).map((c) => ({ value: c.name, label: c.name }));
}
