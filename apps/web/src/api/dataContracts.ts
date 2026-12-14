/** Ad-hoc data contract check (`POST /data-contracts/check`): nothing is stored or changed. */

import { api } from './client';

export type ContractDtype = 'int' | 'float' | 'str' | 'bool' | 'datetime';

export interface ContractColumn {
  name: string;
  dtype: ContractDtype;
  nullable?: boolean;
  min?: number;
  max?: number;
  allowed_values?: Array<string | number | boolean>;
  regex?: string;
}

export interface DataContract {
  columns: ContractColumn[];
  min_rows?: number;
  max_age_hours?: number;
  date_column?: string;
}

export type ViolationCode =
  | 'contract_column_missing'
  | 'contract_type_mismatch'
  | 'contract_null_not_allowed'
  | 'contract_out_of_range'
  | 'contract_unexpected_value'
  | 'contract_dates_unparseable'
  | 'contract_too_few_rows'
  | 'contract_stale_data';

export interface ContractViolation {
  code: ViolationCode | string;
  column: string | null;
  severity: 'error' | 'warn';
  /** Offending rows in the checked sample (0 when the rule is not row based). */
  count: number;
  message: string;
  message_es: string;
}

export interface ContractCheckResult {
  data_source_id: string;
  ok: boolean;
  rows: number;
  rows_checked: number;
  sampled: boolean;
  violations: ContractViolation[];
}

export const dataContractsApi = {
  check: (dataSourceId: string, contract: DataContract) =>
    api
      .post<ContractCheckResult>('/data-contracts/check', { data_source_id: dataSourceId, contract })
      .then((r) => r.data),
};
