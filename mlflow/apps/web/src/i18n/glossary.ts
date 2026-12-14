/**
 * The canonical UI vocabulary (en + es). One concept, one word; one word, one concept.
 *
 * Page titles, empty states, buttons and help text use these terms; the
 * `avoid` words are the older names still found in places that have not been
 * renamed yet. `glossary.test.ts` pins the nav and the page titles to this
 * list, so a rename here is a rename everywhere that test looks.
 *
 * Verbs follow the same rule (see VERBS): the verb says what happens to the
 * thing, so Delete is never used for something that survives.
 */

export interface GlossaryTerm {
  id: string;
  en: string;
  es: string;
  /** What the word means; nothing else may be called this. */
  means: string;
  /** Older words for the same thing, en and es. Do not use in new copy. */
  avoid: { en: string[]; es: string[] };
}

export const TERMS: readonly GlossaryTerm[] = [
  {
    id: 'recipe',
    en: 'Recipe',
    es: 'Receta',
    means: 'What Pipeline Studio builds: preprocessing steps plus a model choice, before training.',
    avoid: { en: ['pipeline'], es: ['pipeline'] },
  },
  {
    id: 'workflow',
    en: 'Workflow',
    es: 'Flujo',
    means: 'A DAG of steps that runs on a schedule or a trigger (orchestration).',
    avoid: { en: ['DAG pipeline', 'orchestration pipeline'], es: ['pipeline DAG'] },
  },
  {
    id: 'model',
    en: 'Model',
    es: 'Modelo',
    means: 'A trained artifact kept in the registry (AutoML, package, upload or fine-tune).',
    avoid: { en: ['saved model', 'registered model', 'model library'], es: ['modelo guardado', 'modelo registrado'] },
  },
  {
    id: 'endpoint',
    en: 'Endpoint',
    es: 'Endpoint',
    means: 'A model served for predictions at a stable address. "Deploy" stays the verb.',
    avoid: { en: ['deployment'], es: ['despliegue'] },
  },
  {
    id: 'run',
    en: 'Run',
    es: 'Ejecución',
    means: 'One execution that trains or evaluates: AutoML, code, HPO or a training job. Trials live inside a run.',
    avoid: { en: ['experiment run', 'job'], es: ['trabajo'] },
  },
  {
    id: 'worker',
    en: 'Worker',
    es: 'Equipo de cómputo',
    means: 'A machine that executes work for the workspace (previously "compute agent").',
    avoid: { en: ['machine', 'compute agent'], es: ['máquina', 'agente de cómputo'] },
  },
  {
    id: 'agent',
    en: 'Agent',
    es: 'Agente',
    means: 'An AI agent (LLM with tools). Never a worker.',
    avoid: { en: [], es: [] },
  },
  {
    id: 'subscription',
    en: 'Subscription',
    es: 'Suscripción',
    means: 'A report or dashboard delivered on a schedule. Webhooks are not subscriptions.',
    avoid: { en: ['scheduled report'], es: ['informe programado'] },
  },
  {
    id: 'statisticalTests',
    en: 'Statistical tests',
    es: 'Pruebas estadísticas',
    means: 'The page of t-tests, ANOVA, regression, survival and forecasting procedures.',
    avoid: { en: ['analyses'], es: ['análisis'] },
  },
  {
    id: 'dataset',
    en: 'Dataset',
    es: 'Conjunto de datos',
    means: 'A table the workspace can train on or query.',
    avoid: { en: [], es: [] },
  },
  {
    id: 'dataSource',
    en: 'Data source',
    es: 'Fuente de datos',
    means: 'Where datasets come from: a file, a database or a connector.',
    avoid: { en: ['connection (for data)'], es: [] },
  },
] as const;

/** What each verb promises. Buttons and dialogs use exactly one of these per action. */
export const VERBS = {
  new: 'Opens a flow that makes a thing from nothing ("New recipe"). In a dialog the confirm button says Create.',
  create: 'Finishes that flow.',
  add: 'Attaches something that already exists to a container (a member, a column, a step).',
  save: 'Keeps edits to the thing you are looking at.',
  apply: 'Uses settings now without keeping a new version.',
  delete: 'Destroys the thing and its data. Always asks first, naming it.',
  remove: 'Detaches it from here; the thing itself survives.',
  revoke: 'Invalidates a key, token or link. Always asks first.',
  archive: 'Hides it from lists and new work; nothing is lost.',
  stop: 'Interrupts running work. Asks first. Worded Stop or "Cancel run", never a bare Cancel on a confirm button.',
  cancel: 'Closes a dialog without doing anything.',
  retry: 'Repeats the request that just failed.',
} as const;

export function term(id: string, lang: 'en' | 'es'): string {
  const t = TERMS.find((x) => x.id === id);
  if (!t) throw new Error(`unknown glossary term: ${id}`);
  return t[lang];
}
