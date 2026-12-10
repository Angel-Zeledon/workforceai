import type { PipelineDefinition } from '@/api/orchestrationTypes';

/** The classic retrain flow, offered as the starting point of a new pipeline. */
export const STARTER_SPEC: PipelineDefinition = {
  name: '',
  description: '',
  params: { data_source_id: { type: 'string', required: true } },
  steps: [
    { id: 'load', type: 'data_load', needs: [], params: { data_source_id: '{{ params.data_source_id }}' } },
    { id: 'validate', type: 'validate', needs: ['load'], params: {}, cache: { enabled: true } },
    { id: 'train', type: 'train', needs: ['validate'], params: { mode: 'automl' } },
    { id: 'gate', type: 'evaluate', needs: ['train'], params: { run_from: 'train' } },
    { id: 'register', type: 'register', needs: ['gate'], params: { from: 'train' }, when: '{{ steps.gate.output.passed }}' },
  ],
};

export const FALLBACK_STEP_TYPES = [
  'data_load',
  'validate',
  'prepare',
  'train',
  'evaluate',
  'register',
  'approval',
  'deploy',
  'python',
  'notebook',
  'batch_predict',
  'notify',
  'condition',
] as const;

export function starterSpec(name: string): PipelineDefinition {
  return { ...STARTER_SPEC, name, steps: STARTER_SPEC.steps.map((s) => ({ ...s, needs: [...s.needs], params: { ...s.params } })) };
}
