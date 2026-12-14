/** The generated form of a tool: one field per catalog param, in catalog order. */
import { useQueries } from '@tanstack/react-query';
import { scienceApi, type ScienceTool } from '@/api/science';
import { ParamField } from './Fields';
import { tableColumnNames, type FieldError, type FormValues, type TableState } from './formState';

export function ParamForm({
  wsId,
  tool,
  values,
  onChange,
  errors,
  disabled,
}: {
  wsId: string;
  tool: ScienceTool;
  values: FormValues;
  onChange: (next: FormValues) => void;
  errors: Record<string, FieldError>;
  disabled?: boolean;
}) {
  const tableParams = tool.params.filter((p) => p.kind === 'table');
  const ids = tableParams.map((p) => {
    const v = values[p.name] as TableState | undefined;
    return v?.mode === 'dataset' && v.datasetId ? v.datasetId : '';
  });
  const queries = useQueries({
    queries: ids.map((id) => ({
      queryKey: ['science-dataset-columns', wsId, id],
      queryFn: () => scienceApi.datasetColumns(wsId, id),
      enabled: !!wsId && !!id,
    })),
  });
  const datasetCols: Record<string, string[]> = {};
  tableParams.forEach((p, i) => {
    datasetCols[p.name] = queries[i]?.data?.columns.map((c) => c.name) ?? [];
  });

  const columnsFor = (table: string | null | undefined): string[] => {
    const name = table ?? tableParams[0]?.name;
    if (!name) return [];
    return tableColumnNames(values[name] as TableState | undefined, datasetCols[name]);
  };

  return (
    <div className="space-y-4">
      {tool.params.map((p) => (
        <ParamField
          key={`${tool.id}.${p.name}`}
          wsId={wsId}
          param={p}
          value={values[p.name]}
          error={errors[p.name]}
          disabled={disabled}
          columns={p.kind === 'column' ? columnsFor(p.table_param) : []}
          datasetColumns={datasetCols[p.name]}
          onChange={(v) => onChange({ ...values, [p.name]: v })}
        />
      ))}
    </div>
  );
}
