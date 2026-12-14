import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { dataSourcesApi } from '@/api/endpoints';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { usePt } from './usePt';

export interface OutputDatasetValue {
  file?: string;
  name?: string;
  data_source_id?: string;
}

/** "Keep the output as a dataset" group of a Python step (`output_dataset` param). */
export function OutputDatasetFields({
  value,
  readOnly,
  onChange,
}: {
  value: OutputDatasetValue | undefined;
  readOnly?: boolean;
  onChange: (next: OutputDatasetValue | undefined) => void;
}) {
  const { t } = usePt();
  const { wsId } = useParams<{ wsId: string }>();
  const sources = useQuery({
    queryKey: ['orch-derived-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId!),
    enabled: !!wsId,
  });
  const derived = (sources.data ?? []).filter((s) => s.kind === 'derived');
  const v = value ?? {};
  const set = (patch: OutputDatasetValue) => {
    const next: OutputDatasetValue = { ...v, ...patch };
    (Object.keys(next) as (keyof OutputDatasetValue)[]).forEach((k) => {
      if (!next[k]) delete next[k];
    });
    onChange(Object.keys(next).length ? next : undefined);
  };
  return (
    <fieldset className="space-y-2" aria-label={t('pipelines.editor.fields.outputGroup')}>
      <legend className="muted small">{t('pipelines.editor.fields.outputGroup')}</legend>
      <HelpLabel
        help="studio.orchOutFile"
        label={<span className="muted small">{t('pipelines.editor.fields.outputFile')}</span>}
        className="field flex flex-col"
      >
        <input
          className="input"
          disabled={readOnly}
          placeholder={t('pipelines.editor.fields.outputFilePlaceholder')}
          value={v.file ?? ''}
          onChange={(e) => set({ file: e.target.value })}
        />
      </HelpLabel>
      <HelpLabel
        help="studio.orchOutName"
        label={<span className="muted small">{t('pipelines.editor.fields.outputName')}</span>}
        className="field flex flex-col"
      >
        <input
          className="input"
          disabled={readOnly || !!v.data_source_id}
          value={v.name ?? ''}
          onChange={(e) => set({ name: e.target.value })}
        />
      </HelpLabel>
      <HelpLabel
        help="studio.orchOutTarget"
        label={<span className="muted small">{t('pipelines.editor.fields.outputTarget')}</span>}
        className="field flex flex-col"
      >
        <select
          className="input"
          disabled={readOnly}
          value={v.data_source_id ?? ''}
          onChange={(e) => set({ data_source_id: e.target.value })}
        >
          <option value="">{t('pipelines.editor.fields.outputNew')}</option>
          {derived.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      </HelpLabel>
    </fieldset>
  );
}

