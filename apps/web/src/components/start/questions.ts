/**
 * "Start with a question": the business questions a new user can pick, and the
 * existing feature that answers each one (use-case template, customer pack,
 * uplift, recommender, "why it changed"). Pure data + pure helpers, so the
 * page stays thin and every rule here is unit-tested.
 *
 * Nothing here trains or decides: it only says which data a question needs,
 * guesses which column holds what, and builds the same pipeline body the
 * template would build, on the user's own columns.
 */
import type { LucideIcon } from 'lucide-react';
import {
  Gift,
  PackageCheck,
  Receipt,
  ShoppingBasket,
  Target,
  TrendingDown,
  TrendingUp,
  UserMinus,
} from 'lucide-react';
import type { UseCaseTemplate } from '@/api/endpoints';
import type { CalendarCountry, ModelSelection, PipelineSpecStep, TaskType } from '@/api/types';

export const QUESTION_IDS = [
  'leave',
  'sales',
  'discount',
  'recommend',
  'why',
  'invoices',
  'leads',
  'restock',
] as const;
export type QuestionId = (typeof QUESTION_IDS)[number];

/** Which existing feature answers the question. */
export type Engine = 'customers' | 'template' | 'uplift' | 'recommender' | 'drivers';

/** What a column of the user's table holds, in the question's terms. */
export type RoleId =
  | 'customer'
  | 'date'
  | 'amount'
  | 'product'
  | 'quantity'
  | 'series'
  | 'treatment'
  | 'outcome'
  | 'id';

export interface Requirement {
  role: RoleId;
  required: boolean;
}

/**
 * Where "try it with example data" comes from: the template's own project,
 * the customer pack's example orders, or a bundled sample table added to the
 * workspace (then the normal own-data path runs on it).
 */
export type ExampleSource = 'template' | 'orders' | 'sample';

export interface Question {
  id: QuestionId;
  icon: LucideIcon;
  engine: Engine;
  /** Template whose defaults (task, models, folds, metric, forecast) the question uses. */
  templateId?: string;
  example: ExampleSource;
  /** `example: 'sample'`: the bundled sample table. */
  sample?: string;
  requirements: Requirement[];
}

const req = (role: RoleId): Requirement => ({ role, required: true });
const opt = (role: RoleId): Requirement => ({ role, required: false });

export const QUESTIONS: readonly Question[] = [
  {
    id: 'leave',
    icon: UserMinus,
    engine: 'customers',
    example: 'orders',
    requirements: [req('customer'), req('date'), req('amount'), opt('product')],
  },
  {
    id: 'sales',
    icon: TrendingUp,
    engine: 'template',
    templateId: 'store-daily-forecast',
    example: 'template',
    requirements: [req('date'), req('outcome'), opt('series')],
  },
  {
    id: 'discount',
    icon: Gift,
    engine: 'uplift',
    // The yes/no defaults of the lead case (models, folds, AUC) train the outcome model.
    templateId: 'lead-scoring',
    // A past campaign with a random control group (example data).
    example: 'sample',
    sample: 'caso_campana',
    requirements: [req('treatment'), req('outcome'), opt('id')],
  },
  {
    id: 'recommend',
    icon: ShoppingBasket,
    engine: 'recommender',
    example: 'orders',
    requirements: [req('customer'), req('product'), opt('quantity'), opt('date')],
  },
  {
    id: 'why',
    icon: TrendingDown,
    engine: 'drivers',
    example: 'orders',
    requirements: [req('date'), req('amount'), opt('product')],
  },
  {
    id: 'invoices',
    icon: Receipt,
    engine: 'template',
    templateId: 'invoice-late-payment',
    example: 'template',
    requirements: [req('outcome'), opt('id'), opt('amount')],
  },
  {
    id: 'leads',
    icon: Target,
    engine: 'template',
    templateId: 'lead-scoring',
    example: 'template',
    requirements: [req('outcome'), opt('id')],
  },
  {
    id: 'restock',
    icon: PackageCheck,
    engine: 'template',
    templateId: 'restock-units',
    example: 'template',
    requirements: [req('outcome'), opt('product'), opt('date')],
  },
];

export function isQuestionId(v: string | null | undefined): v is QuestionId {
  return !!v && (QUESTION_IDS as readonly string[]).includes(v);
}

/** URL of the guided flow, optionally on one question. */
export function startPath(wsId: string, question?: QuestionId): string {
  const base = `/workspaces/${encodeURIComponent(wsId)}/start`;
  return question ? `${base}?q=${question}` : base;
}

export function questionById(id: QuestionId): Question {
  return QUESTIONS.find((q) => q.id === id)!;
}

/** The question trains a model in the flow (and so gets the data doctor and a run). */
export function trainsModel(q: Question): boolean {
  return q.engine === 'template' || q.engine === 'uplift';
}

// ─── column matching ──────────────────────────────────────────────

/** Lower case, accents removed, separators as `_`. */
export function normalizeName(name: string): string {
  return name
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
}

/** A token that marks an identifier ("id", "code", "no"...): such a column is never a measure. */
const ID_TOKEN = /(^|_)(id|code|codigo|number|numero|no|ref|key)(_|$)/;
const ID_HINT = new RegExp(`${ID_TOKEN.source}|^(invoice|factura|lead|order|pedido)(_|$)`);

/** Name hints (English and Spanish) per role; outcome hints depend on the question. */
const HINTS: Record<Exclude<RoleId, 'outcome'>, RegExp> = {
  customer: /(customer|client|cliente|buyer|comprador|shopper|email|correo|account|cuenta)/,
  date: /(date|fecha|day|dia|month|mes|week|semana|time|created|ordered|period|periodo)/,
  amount: /(amount|importe|total|revenue|ingreso|sales|ventas|venta|net_sales|monto|valor|value|price|precio|spent|gasto)/,
  product: /(product|producto|item|sku|articulo|article)/,
  quantity: /(qty|quantity|cantidad|units|unidades|uds)/,
  series: /(store|tienda|branch|sucursal|shop|local|product|producto|sku)/,
  treatment: /(offer|oferta|discount|descuento|coupon|cupon|promo|treat|campaign|campana|got_)/,
  id: ID_HINT,
};

/**
 * Stronger treatment hints, tried first: "who got it" beats a mere mention of
 * coupons ("cupones_usados_12m" is a count, "recibio_oferta" is the group).
 */
const TREATMENT_FIRST = /(recib|receiv|got_|sent_|enviad|treated|tratad|control|grupo|group|in_campaign|en_campana)/;

const OUTCOME_HINTS: Record<QuestionId, RegExp | null> = {
  leave: null,
  sales: /(sales|ventas|venta|revenue|ingreso|amount|importe|total|units|unidades)/,
  // Whole first word only: "dias_desde_ultima_compra" or "pedidos_12m" are not the outcome.
  discount: /^(bought|purchased|converted|redeemed|responded|compro|compra|convirtio|canjeo|respondio)(_|$)/,
  recommend: null,
  why: null,
  invoices: /(late|retras|mora|overdue|atras|delay)/,
  leads: /(convert|won|ganad|became|closed|cerrad|customer|cliente|bought|compr)/,
  restock: /(reorder|repon|repos|units|unidades|demand|demanda|need|necesit)/,
};

/** Template column standing for a role (its exact name is the strongest hint). */
function templateColumnFor(role: RoleId, tpl: UseCaseTemplate | undefined): string | undefined {
  if (!tpl) return undefined;
  if (role === 'outcome') return tpl.target ?? undefined;
  if (role === 'date' || role === 'id') return tpl.columns.find((c) => c.role === role)?.name;
  return undefined;
}

export type ColumnMap = Partial<Record<RoleId, string>>;

const MEASURE_ROLES = new Set<RoleId>(['outcome', 'amount', 'quantity', 'date', 'treatment']);

/**
 * Best guess of which column holds each role: the template's own column name
 * first, then name hints. A column is used for one role at most; required
 * roles are matched first.
 */
export function matchColumns(
  question: Question,
  columns: readonly string[],
  template?: UseCaseTemplate,
): ColumnMap {
  const used = new Set<string>();
  const out: ColumnMap = {};
  const norm = columns.map((c) => ({ c, n: normalizeName(c) }));
  const ordered = [
    ...question.requirements.filter((r) => r.required),
    ...question.requirements.filter((r) => !r.required),
  ];
  for (const { role } of ordered) {
    const exact = templateColumnFor(role, template);
    const hint = role === 'outcome' ? OUTCOME_HINTS[question.id] : HINTS[role];
    // An identifier ("order_id", "invoice_no") is never a measure, a date or a yes/no.
    const free = norm.filter((x) => !used.has(x.c) && !(MEASURE_ROLES.has(role) && ID_TOKEN.test(x.n)));
    const hit =
      (exact ? free.find((x) => x.n === normalizeName(exact)) : undefined) ??
      (role === 'treatment' ? free.find((x) => TREATMENT_FIRST.test(x.n)) : undefined) ??
      (hint ? free.find((x) => hint.test(x.n)) : undefined);
    if (hit) {
      out[role] = hit.c;
      used.add(hit.c);
    }
  }
  return out;
}

/** Required roles with no column picked. */
export function missingRoles(question: Question, map: ColumnMap): RoleId[] {
  return question.requirements.filter((r) => r.required && !map[r.role]).map((r) => r.role);
}

/** Two roles pointing at the same column (the user picked it twice). */
export function duplicateRoles(map: ColumnMap): RoleId[] {
  const seen = new Map<string, RoleId>();
  const dup: RoleId[] = [];
  for (const [role, col] of Object.entries(map) as [RoleId, string | undefined][]) {
    if (!col) continue;
    if (seen.has(col)) dup.push(role);
    else seen.set(col, role);
  }
  return dup;
}

// ─── pipeline on the user's own table ─────────────────────────────

export interface OwnPipeline {
  task: TaskType;
  target: string;
  steps: PipelineSpecStep[];
  selection: ModelSelection;
}

const ROLES_IN_TEMPLATE: RoleId[] = ['outcome', 'date', 'id'];

/**
 * The template's steps renamed onto the user's columns: a step is kept only
 * when every column it names exists in the user's table after renaming.
 */
export function adaptTemplateSteps(
  tpl: UseCaseTemplate,
  map: ColumnMap,
  columns: readonly string[],
): PipelineSpecStep[] {
  const rename = new Map<string, string>();
  for (const role of ROLES_IN_TEMPLATE) {
    const from = templateColumnFor(role, tpl);
    const to = map[role];
    if (from && to) rename.set(from, to);
  }
  const have = new Set(columns);
  return (tpl.preprocessing ?? [])
    .map((s) => {
      const raw = s as { id: string; type: string; columns: string[]; params?: Record<string, unknown> };
      return {
        id: raw.id,
        type: raw.type,
        columns: raw.columns.map((c) => rename.get(c) ?? c),
        params: { ...(raw.params ?? {}) },
        enabled: true,
      };
    })
    .filter((s) => s.columns.every((c) => have.has(c)));
}

/** `steps` without `columns`; a step that named only those columns goes (one that named none stays). */
function withoutColumns(steps: PipelineSpecStep[], columns: string[]): PipelineSpecStep[] {
  return steps
    .map((s) => ({ step: s, cols: s.columns.filter((c) => !columns.includes(c)) }))
    .filter(({ step, cols }) => step.columns.length === 0 || cols.length > 0)
    .map(({ step, cols }) => ({ ...step, columns: cols }));
}

/** `steps` with `columns` left out (a drop step is added, and no other step keeps them). */
export function withDropped(steps: PipelineSpecStep[], columns: string[]): PipelineSpecStep[] {
  const drop = columns.filter(Boolean);
  if (drop.length === 0) return steps;
  const cleaned = steps.flatMap((s) => (s.type === 'drop_columns' ? [s] : withoutColumns([s], drop)));
  const existing = cleaned.find((s) => s.type === 'drop_columns');
  if (existing) {
    return cleaned.map((s) =>
      s === existing ? { ...s, columns: [...new Set([...s.columns, ...drop])] } : s,
    );
  }
  return [...cleaned, { id: 'start-drop-ids', type: 'drop_columns', columns: drop, params: {}, enabled: true }];
}

/** Steps with unique ids (recommended and template steps may share one). */
function uniqueIds(steps: PipelineSpecStep[]): PipelineSpecStep[] {
  const seen = new Set<string>();
  return steps.map((s, i) => {
    const id = seen.has(s.id) ? `${s.id}-${i}` : s.id;
    seen.add(id);
    return { ...s, id };
  });
}

/**
 * The pipeline the question's template would build, on the user's table:
 * same task, models, folds and ranking metric; the user's outcome column as
 * target; forecasting reads the user's date (and series) column and, when a
 * country is given, its public-holiday calendar. Supervised cases use the
 * steps the server recommends for this table (`recommended`), the id column
 * left out; forecasting keeps the template steps that still apply.
 */
export function buildOwnPipeline(args: {
  template: UseCaseTemplate;
  map: ColumnMap;
  columns: readonly string[];
  recommended?: PipelineSpecStep[];
  country?: CalendarCountry | '';
}): OwnPipeline {
  const { template: tpl, map, columns, recommended = [], country } = args;
  const target = map.outcome ?? '';
  const base = (tpl.model_selection ?? { mode: 'compare' }) as ModelSelection;
  const selection: ModelSelection = JSON.parse(JSON.stringify(base)) as ModelSelection;
  if (tpl.task === 'time_series') {
    const forecast = { ...(selection.forecast ?? {}) };
    if (map.date) forecast.date_column = map.date;
    if (map.series) forecast.series_column = map.series;
    else delete forecast.series_column;
    if (country) forecast.calendar = { country, events: true };
    selection.forecast = forecast;
    return { task: tpl.task, target, steps: adaptTemplateSteps(tpl, map, columns), selection };
  }
  // The target is never a feature: no step may touch it.
  const keep = withoutColumns(uniqueIds(recommended), [target]);
  const steps = withDropped(keep, map.id && map.id !== target ? [map.id] : []);
  return { task: tpl.task, target, steps, selection };
}

/** Id of the best finished candidate in a run's trial list, if any. */
export function bestTrialId(items: { id: string; is_best: boolean; status: string; is_baseline?: boolean }[]): string | null {
  const best = items.find((x) => x.is_best && x.status === 'succeeded');
  return best?.id ?? null;
}

/** Where the answer of a trained question is shown (the existing Impact or Uplift tab). */
export function resultPath(question: Question, runId: string, trialId: string | null): string {
  if (!trialId) return `/runs/${encodeURIComponent(runId)}`;
  const tab = question.engine === 'uplift' ? 'uplift' : 'impact';
  return `/runs/${encodeURIComponent(runId)}/trials/${encodeURIComponent(trialId)}?tab=${tab}`;
}

/** A small orders file in the shape every orders question reads (for "download an example"). */
export const EXAMPLE_ORDERS_CSV = [
  'order_id,customer,date,product,quantity,amount,channel',
  'A-1001,ana@example.com,2026-01-04,Coffee beans 1kg,2,31.80,web',
  'A-1002,luis@example.com,2026-01-05,Espresso cups,1,18.50,store',
  'A-1003,ana@example.com,2026-02-11,Coffee beans 1kg,1,15.90,web',
  'A-1004,marta@example.com,2026-02-15,Grinder,1,64.00,web',
  'A-1005,luis@example.com,2026-03-02,Coffee beans 1kg,3,47.70,store',
  'A-1006,pablo@example.com,2026-03-09,Filters (100),2,9.80,web',
  '',
].join('\n');

/** Campaign file shape for the discount question (who got the offer, who bought). */
export const EXAMPLE_CAMPAIGN_CSV = [
  'customer,got_offer,bought,orders_last_year,spent_last_year,months_as_customer',
  'C-001,1,1,6,240.50,18',
  'C-002,0,0,1,35.00,3',
  'C-003,1,0,2,80.00,7',
  'C-004,0,1,9,512.10,30',
  'C-005,1,1,3,99.90,11',
  '',
].join('\n');
