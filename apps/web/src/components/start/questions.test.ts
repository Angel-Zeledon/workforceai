import { describe, expect, it } from 'vitest';
import type { UseCaseTemplate } from '@/api/endpoints';
import type { PipelineSpecStep } from '@/api/types';
import {
  QUESTIONS,
  QUESTION_IDS,
  adaptTemplateSteps,
  bestTrialId,
  buildOwnPipeline,
  duplicateRoles,
  isQuestionId,
  matchColumns,
  missingRoles,
  normalizeName,
  questionById,
  resultPath,
  startPath,
  trainsModel,
  withDropped,
} from './questions';

function tpl(over: Partial<UseCaseTemplate>): UseCaseTemplate {
  return {
    id: 'x',
    version: 1,
    title: 'X',
    description: '',
    task: 'classification',
    sample_dataset: 'x',
    target: null,
    algorithms: [],
    preprocessing: [],
    icon: '',
    minutes: 2,
    problem: '',
    who: '',
    metric_why: '',
    models_why: '',
    own_data: '',
    result_use: '',
    expected: { metric: 'AUC', low: 0.6, high: 0.8 },
    columns: [],
    steps: [],
    forecast: null,
    ...over,
  };
}

const step = (id: string, type: string, columns: string[]): PipelineSpecStep => ({
  id,
  type,
  columns,
  params: {},
  enabled: true,
});

const SALES = tpl({
  id: 'store-daily-forecast',
  task: 'time_series',
  target: 'ventas',
  preprocessing: [
    { id: 'log-target', type: 'log_transform', columns: ['ventas'] },
    { id: 'fill-temp', type: 'simple_imputer', columns: ['temperatura_media'] },
  ],
  columns: [
    { name: 'fecha', role: 'date', kind: 'date', meaning: '' },
    { name: 'ventas', role: 'target', kind: 'numeric', meaning: '' },
  ],
  model_selection: {
    mode: 'compare',
    forecast: { fh: 14, fold: 3, date_column: 'fecha', gap_fill: 'zero' },
  },
});

const INVOICES = tpl({
  id: 'invoice-late-payment',
  target: 'retraso_mas_30d',
  columns: [
    { name: 'factura_id', role: 'id', kind: 'text', meaning: '' },
    { name: 'retraso_mas_30d', role: 'target', kind: 'binary', meaning: '' },
  ],
  model_selection: { mode: 'compare', fold: 5, sort: 'AUC' } as UseCaseTemplate['model_selection'],
});

describe('question catalogue', () => {
  it('has 8 questions with unique ids, each answered by an existing feature', () => {
    expect(QUESTIONS.map((q) => q.id)).toEqual([...QUESTION_IDS]);
    expect(QUESTIONS).toHaveLength(8);
    for (const q of QUESTIONS) {
      expect(q.requirements.some((r) => r.required)).toBe(true);
      if (q.engine === 'template' || q.engine === 'uplift') expect(q.templateId).toBeTruthy();
      if (q.example === 'template') expect(q.templateId).toBeTruthy();
    }
  });

  it('knows which questions train a model', () => {
    expect(trainsModel(questionById('sales'))).toBe(true);
    expect(trainsModel(questionById('discount'))).toBe(true);
    expect(trainsModel(questionById('leave'))).toBe(false);
    expect(trainsModel(questionById('recommend'))).toBe(false);
    expect(trainsModel(questionById('why'))).toBe(false);
  });

  it('validates ids from the URL and builds the flow URL', () => {
    expect(isQuestionId('leave')).toBe(true);
    expect(isQuestionId('nope')).toBe(false);
    expect(isQuestionId(null)).toBe(false);
    expect(startPath('w 1')).toBe('/workspaces/w%201/start');
    expect(startPath('w1', 'sales')).toBe('/workspaces/w1/start?q=sales');
  });
});

describe('matchColumns', () => {
  it('normalizes accents, case and separators', () => {
    expect(normalizeName(' Fecha de Envío ')).toBe('fecha_de_envio');
    expect(normalizeName('Customer-ID')).toBe('customer_id');
  });

  it('finds the orders columns in English and Spanish names', () => {
    const q = questionById('leave');
    expect(matchColumns(q, ['order_id', 'customer_email', 'order_date', 'product', 'qty', 'total'])).toEqual({
      customer: 'customer_email',
      date: 'order_date',
      amount: 'total',
      product: 'product',
    });
    expect(matchColumns(q, ['Pedido', 'Cliente', 'Fecha', 'Artículo', 'Importe'])).toEqual({
      customer: 'Cliente',
      date: 'Fecha',
      amount: 'Importe',
      product: 'Artículo',
    });
  });

  it("prefers the template's own column names, then hints, and uses a column once", () => {
    const q = questionById('sales');
    expect(matchColumns(q, ['fecha', 'ventas', 'tienda'], SALES)).toEqual({
      date: 'fecha',
      outcome: 'ventas',
      series: 'tienda',
    });
    expect(matchColumns(q, ['day', 'revenue'], SALES)).toEqual({ date: 'day', outcome: 'revenue' });
    const inv = matchColumns(questionById('invoices'), ['factura_id', 'importe', 'pagada_con_retraso'], INVOICES);
    expect(inv).toEqual({ outcome: 'pagada_con_retraso', id: 'factura_id', amount: 'importe' });
  });

  it('matches the campaign shape of the discount question', () => {
    expect(matchColumns(questionById('discount'), ['customer', 'got_offer', 'bought', 'spent_last_year'])).toEqual({
      treatment: 'got_offer',
      outcome: 'bought',
    });
  });

  it('discount on the example campaign: the group beats a coupon count, ids and counts are not the outcome', () => {
    const q = questionById('discount');
    expect(q.example).toBe('sample');
    expect(q.sample).toBe('caso_campana');
    const cols = [
      'id_cliente',
      'region',
      'canal',
      'meses_como_cliente',
      'pedidos_12m',
      'gasto_12m',
      'dias_desde_ultima_compra',
      'cupones_usados_12m',
      'recibio_oferta',
      'compro',
    ];
    expect(matchColumns(q, cols)).toEqual({ treatment: 'recibio_oferta', outcome: 'compro', id: 'id_cliente' });
    // An id column is never read as a yes/no.
    expect(matchColumns(q, ['offer_id', 'got_offer', 'bought'])).toEqual({
      treatment: 'got_offer',
      outcome: 'bought',
      id: 'offer_id',
    });
  });

  it('lists the needs still missing and columns picked twice', () => {
    const q = questionById('leave');
    expect(missingRoles(q, { customer: 'c' })).toEqual(['date', 'amount']);
    expect(missingRoles(q, { customer: 'c', date: 'd', amount: 'a' })).toEqual([]);
    expect(duplicateRoles({ customer: 'c', date: 'd', amount: 'd' })).toEqual(['amount']);
    expect(duplicateRoles({ customer: 'c', date: 'd' })).toEqual([]);
  });
});

describe('buildOwnPipeline', () => {
  it('forecasting: renames the template onto the user columns and adds the holiday calendar', () => {
    const p = buildOwnPipeline({
      template: SALES,
      map: { date: 'day', outcome: 'revenue', series: 'store' },
      columns: ['day', 'revenue', 'store'],
      country: 'MX',
    });
    expect(p.task).toBe('time_series');
    expect(p.target).toBe('revenue');
    // The temperature step names a column the user does not have.
    expect(p.steps.map((s) => [s.id, s.columns])).toEqual([['log-target', ['revenue']]]);
    expect(p.selection.forecast).toEqual({
      fh: 14,
      fold: 3,
      gap_fill: 'zero',
      date_column: 'day',
      series_column: 'store',
      calendar: { country: 'MX', events: true },
    });
    // The template's own settings are not changed.
    expect(SALES.model_selection?.forecast?.date_column).toBe('fecha');
  });

  it('forecasting without a country or series leaves them out', () => {
    const p = buildOwnPipeline({ template: SALES, map: { date: 'fecha', outcome: 'ventas' }, columns: ['fecha', 'ventas'] });
    expect(p.selection.forecast?.calendar).toBeUndefined();
    expect(p.selection.forecast?.series_column).toBeUndefined();
  });

  it('yes/no: the recommended steps, never on the target, with the id column dropped', () => {
    const p = buildOwnPipeline({
      template: INVOICES,
      map: { outcome: 'late', id: 'invoice_no' },
      columns: ['invoice_no', 'amount', 'late', 'segment'],
      recommended: [
        step('impute', 'simple_imputer', ['amount', 'late']),
        step('encode', 'one_hot_encoder', ['segment', 'invoice_no']),
        step('scale-all', 'standard_scaler', []),
        step('target-only', 'log_transform', ['late']),
      ],
    });
    expect(p.task).toBe('classification');
    expect(p.target).toBe('late');
    expect(p.selection).toEqual({ mode: 'compare', fold: 5, sort: 'AUC' });
    expect(p.steps.map((s) => [s.id, s.type, s.columns])).toEqual([
      ['impute', 'simple_imputer', ['amount']],
      ['encode', 'one_hot_encoder', ['segment']],
      ['scale-all', 'standard_scaler', []],
      ['start-drop-ids', 'drop_columns', ['invoice_no']],
    ]);
  });

  it('withDropped joins an existing drop step; adaptTemplateSteps keeps steps whose columns exist', () => {
    const s = withDropped([step('d', 'drop_columns', ['a']), step('x', 'simple_imputer', ['b', 'id'])], ['id']);
    expect(s.map((x) => [x.id, x.columns])).toEqual([
      ['d', ['a', 'id']],
      ['x', ['b']],
    ]);
    expect(adaptTemplateSteps(SALES, { outcome: 'v' }, ['v', 'temperatura_media']).map((x) => x.columns)).toEqual([
      ['v'],
      ['temperatura_media'],
    ]);
  });
});

describe('answer links', () => {
  const items = [
    { id: 't1', is_best: false, status: 'succeeded' },
    { id: 't2', is_best: true, status: 'succeeded' },
  ];

  it('opens Impact on the best model, Uplift for the discount question', () => {
    expect(bestTrialId(items)).toBe('t2');
    expect(bestTrialId([{ id: 't9', is_best: true, status: 'failed' }])).toBeNull();
    expect(resultPath(questionById('invoices'), 'r1', 't2')).toBe('/runs/r1/trials/t2?tab=impact');
    expect(resultPath(questionById('discount'), 'r1', 't2')).toBe('/runs/r1/trials/t2?tab=uplift');
    expect(resultPath(questionById('sales'), 'r1', null)).toBe('/runs/r1');
  });
});
