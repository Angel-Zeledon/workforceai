import type { ReactNode } from 'react';
import type { PrepStep } from '@/api/dataprep';
import {
  ComputeForm,
  DedupeForm,
  FilterForm,
  GroupForm,
  JoinForm,
  PivotForm,
  RenameForm,
  SampleForm,
  SelectForm,
  SortForm,
  UnionForm,
  UnpivotForm,
  type FormProps,
} from './StepForms';

export const FORMS: Record<PrepStep['op'], (p: FormProps) => ReactNode> = {
  join: JoinForm,
  union: UnionForm,
  filter: FilterForm,
  select: SelectForm,
  rename: RenameForm,
  group_by: GroupForm,
  pivot: PivotForm,
  unpivot: UnpivotForm,
  compute: ComputeForm,
  sort: SortForm,
  dedupe: DedupeForm,
  sample: SampleForm,
};
