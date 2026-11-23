import { describe, expect, it } from 'vitest';
import { applyDefaults, stripDefaults } from './DynamicForm.helpers';
import type { SetupParam, SetupParamSchema } from '@/api/types';

/** Seeding / stripping of schema defaults for the experiment setup params. */

const mkParam = (p: Partial<SetupParam> & Pick<SetupParam, 'name' | 'kind'>): SetupParam => ({
  default: null,
  description: '',
  choices: null,
  minimum: null,
  maximum: null,
  required: false,
  group: 'General',
  ...p,
});


describe('applyDefaults / stripDefaults', () => {
  const schema: SetupParamSchema = {
    task: 'classification',
    groups: ['Data', 'Preprocessing'],
    parameters: [
      mkParam({ name: 'train_size', kind: 'float', default: 0.7, group: 'Data' }),
      mkParam({ name: 'fold', kind: 'int', default: 10, group: 'Data' }),
      mkParam({
        name: 'normalize',
        kind: 'bool',
        default: false,
        group: 'Preprocessing',
      }),
      mkParam({ name: 'target', kind: 'column', default: null, group: 'Data' }),
    ],
  };

  it('applies defaults but preserves user overrides', () => {
    const merged = applyDefaults(schema, { fold: 5 });
    expect(merged).toEqual({ train_size: 0.7, fold: 5, normalize: false });
  });

  it('strips values equal to defaults + empty values — only user intent survives', () => {
    const stripped = stripDefaults(schema, {
      train_size: 0.7,   // default
      fold: 5,           // overridden
      normalize: true,   // overridden
      target: '',        // empty
    });
    expect(stripped).toEqual({ fold: 5, normalize: true });
  });
});

// ─────────────────────────────────────────────────────── DynamicForm
