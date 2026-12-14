import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { usePt } from './usePt';
import { localizeCode } from '@/api/errors';
import type { PipelineStep, StepTypeInfo, ValidationIssue } from '@/api/orchestrationTypes';
import { paramText, parseParam, wouldCycle } from './graph';
import { OutputDatasetFields, type OutputDatasetValue } from './OutputDatasetFields';

export interface StepFormProps {
  step: PipelineStep;
  allSteps: readonly PipelineStep[];
  stepTypes: readonly StepTypeInfo[];
  issues?: readonly ValidationIssue[];
  readOnly?: boolean;
  onChange: (patch: Partial<PipelineStep>) => void;
  onRemove: () => void;
}

function numberOrUndefined(v: string): number | undefined {
  if (v.trim() === '') return undefined;
  const n = Number(v);
  return Number.isFinite(n) ? n : undefined;
}

export function StepForm({ step, allSteps, stepTypes, issues = [], readOnly, onChange, onRemove }: StepFormProps) {
  const { t } = usePt();
  const info = stepTypes.find((s) => s.type === step.type);
  const schema = info?.params_schema ?? [];
  const [jsonText, setJsonText] = useState(() => JSON.stringify(step.params ?? {}, null, 2));
  const [jsonError, setJsonError] = useState(false);
  const mine = issues.filter((i) => i.step_id === step.id);
  const cacheAllowed = info ? info.cacheable !== false && !info.side_effects : true;

  const setParam = (name: string, type: string, text: string) => {
    const next = { ...step.params };
    const v = parseParam(text, type);
    if (v === undefined) delete next[name];
    else next[name] = v;
    onChange({ params: next });
  };

  return (
    <form className="space-y-3 text-sm" aria-label={t('pipelines.editor.stepForm', { id: step.id })} onSubmit={(e) => e.preventDefault()}>
      {mine.length > 0 && (
        <ul className="m-0 list-none space-y-1 p-0 text-danger-600" role="alert">
          {mine.map((i, k) => (
            <li key={k}>{localizeCode(i.code, i.params ?? {}, i.message ?? i.code)}</li>
          ))}
        </ul>
      )}
<HelpLabel help="studio.orchStepId" label={<span className="muted small">{t('pipelines.editor.fields.id')}</span>} className="field flex flex-col">
        <input
          className="input"
          value={step.id}
          disabled={readOnly}
          onChange={(e) => onChange({ id: e.target.value })}
        />
      </HelpLabel>
<HelpLabel help="studio.orchStepName" label={<span className="muted small">{t('pipelines.editor.fields.name')}</span>} className="field flex flex-col">
        <input className="input" value={step.name ?? ''} disabled={readOnly} onChange={(e) => onChange({ name: e.target.value || undefined })} />
      </HelpLabel>
<HelpLabel help="studio.orchStepType" label={<span className="muted small">{t('pipelines.editor.fields.type')}</span>} className="field flex flex-col">
        <select className="input" value={step.type} disabled={readOnly} onChange={(e) => onChange({ type: e.target.value })}>
          {!stepTypes.some((s) => s.type === step.type) && <option value={step.type}>{step.type}</option>}
          {stepTypes.map((s) => (
            <option key={s.type} value={s.type}>
              {s.label ?? s.type}
            </option>
          ))}
        </select>
        {info?.description && <span className="muted small mt-1">{info.description}</span>}
      </HelpLabel>

      <fieldset className="space-y-1">
        <legend className="muted small">
          <WithHelp id="studio.orchNeeds">{t('pipelines.editor.fields.needs')}</WithHelp>
        </legend>
        {allSteps.filter((s) => s.id !== step.id).length === 0 && (
          <p className="muted small m-0">{t('pipelines.editor.noOtherSteps')}</p>
        )}
        {allSteps
          .filter((s) => s.id !== step.id)
          .map((s) => {
            const checked = step.needs.includes(s.id);
            const blocked = !checked && wouldCycle(allSteps, s.id, step.id);
            return (
              <label key={s.id} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={readOnly || blocked}
                  onChange={() =>
                    onChange({ needs: checked ? step.needs.filter((n) => n !== s.id) : [...step.needs, s.id] })
                  }
                />
                <span>{s.id}</span>
              </label>
            );
          })}
      </fieldset>

      <fieldset className="space-y-2">
        <legend className="muted small">
          <WithHelp id="studio.orchParams">{t('pipelines.editor.fields.params')}</WithHelp>
        </legend>
        {schema.length > 0 ? (
          schema.filter((p) => !(step.type === 'python' && p.name === 'output_dataset')).map((p) => (
<HelpLabel key={p.name} help="studio.orchStepParam" label={<span className="muted small">{p.name}{p.required ? ' *' : ''}</span>} className="field flex flex-col">
              {p.enum?.length ? (
                <select
                  className="input"
                  disabled={readOnly}
                  value={paramText(step.params[p.name])}
                  onChange={(e) => setParam(p.name, p.type, e.target.value)}
                >
                  <option value="" />
                  {p.enum.map((o) => (
                    <option key={o} value={o}>
                      {o}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  className="input"
                  disabled={readOnly}
                  value={paramText(step.params[p.name])}
                  onChange={(e) => setParam(p.name, p.type, e.target.value)}
                />
              )}
              {p.description && <span className="muted small mt-0.5">{p.description}</span>}
            </HelpLabel>
          ))
        ) : (
<HelpLabel help="studio.orchParamsJson" label={<span className="muted small">{t('pipelines.editor.fields.paramsJson')}</span>} className="field flex flex-col">
            <textarea
              className="input font-mono"
              rows={5}
              disabled={readOnly}
              aria-invalid={jsonError}
              value={jsonText}
              onChange={(e) => {
                setJsonText(e.target.value);
                try {
                  const v = JSON.parse(e.target.value || '{}');
                  if (v && typeof v === 'object' && !Array.isArray(v)) {
                    setJsonError(false);
                    onChange({ params: v as Record<string, unknown> });
                  } else setJsonError(true);
                } catch {
                  setJsonError(true);
                }
              }}
            />
            {jsonError && <span className="small text-danger-600">{t('pipelines.editor.badJson')}</span>}
          </HelpLabel>
        )}
      </fieldset>

      {step.type === 'python' && (
        <OutputDatasetFields
          value={step.params?.output_dataset as OutputDatasetValue | undefined}
          readOnly={readOnly}
          onChange={(next) => {
            const params = { ...step.params };
            if (next === undefined) delete params.output_dataset;
            else params.output_dataset = next;
            onChange({ params });
          }}
        />
      )}

<HelpLabel help="studio.orchWhen" label={<span className="muted small">{t('pipelines.editor.fields.when')}</span>} className="field flex flex-col">
        <input className="input font-mono" placeholder="{{ steps.gate.output.passed }}" disabled={readOnly} value={step.when ?? ''} onChange={(e) => onChange({ when: e.target.value || undefined })} />
      </HelpLabel>
<HelpLabel help="studio.orchForeach" label={<span className="muted small">{t('pipelines.editor.fields.foreach')}</span>} className="field flex flex-col">
        <input className="input font-mono" placeholder="{{ params.models }}" disabled={readOnly} value={step.foreach ?? ''} onChange={(e) => onChange({ foreach: e.target.value || undefined })} />
      </HelpLabel>
      {step.foreach && (
<HelpLabel help="studio.orchMaxParallel" label={<span className="muted small">{t('pipelines.editor.fields.maxParallel')}</span>} className="field flex flex-col">
          <input className="input" type="number" min={1} max={16} disabled={readOnly} value={step.max_parallel ?? ''} onChange={(e) => onChange({ max_parallel: numberOrUndefined(e.target.value) })} />
        </HelpLabel>
      )}

      <div className="grid grid-cols-2 gap-2">
<HelpLabel help="studio.orchRetries" label={<span className="muted small">{t('pipelines.editor.fields.retries')}</span>} className="field flex flex-col">
          <input
            className="input"
            type="number"
            min={1}
            max={10}
            disabled={readOnly}
            value={step.retry?.max_attempts ?? ''}
            onChange={(e) => {
              const n = numberOrUndefined(e.target.value);
              onChange({ retry: n === undefined ? undefined : { ...step.retry, max_attempts: n } });
            }}
          />
        </HelpLabel>
<HelpLabel help="studio.orchBackoff" label={<span className="muted small">{t('pipelines.editor.fields.backoff')}</span>} className="field flex flex-col">
          <input
            className="input"
            type="number"
            min={0}
            disabled={readOnly || !step.retry}
            value={step.retry?.backoff_seconds ?? ''}
            onChange={(e) => onChange({ retry: { ...step.retry, backoff_seconds: numberOrUndefined(e.target.value) } })}
          />
        </HelpLabel>
      </div>
<HelpLabel help="studio.orchTimeout" label={<span className="muted small">{t('pipelines.editor.fields.timeout')}</span>} className="field flex flex-col">
        <input className="input" type="number" min={1} disabled={readOnly} value={step.timeout_seconds ?? ''} onChange={(e) => onChange({ timeout_seconds: numberOrUndefined(e.target.value) })} />
      </HelpLabel>
      <div className="flex items-center gap-1">
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          disabled={readOnly || !cacheAllowed}
          checked={step.cache?.enabled === true}
          onChange={(e) => onChange({ cache: e.target.checked ? { enabled: true } : undefined })}
        />
        <span>{t('pipelines.editor.fields.cache')}</span>
      </label>
      <HelpTip id="studio.orchCache" />
      </div>
      {!cacheAllowed && <p className="muted small m-0">{t('pipelines.editor.cacheNotAllowed')}</p>}
<HelpLabel help="studio.orchOnFailure" label={<span className="muted small">{t('pipelines.editor.fields.onFailure')}</span>} className="field flex flex-col">
        <select className="input" disabled={readOnly} value={step.on_failure ?? 'fail'} onChange={(e) => onChange({ on_failure: e.target.value === 'continue' ? 'continue' : undefined })}>
          <option value="fail">{t('pipelines.editor.onFailure.fail')}</option>
          <option value="continue">{t('pipelines.editor.onFailure.continue')}</option>
        </select>
      </HelpLabel>
      {!readOnly && (
        <button type="button" className="btn-secondary text-danger-600" onClick={onRemove}>
          {t('pipelines.editor.removeStep')}
        </button>
      )}
    </form>
  );
}
