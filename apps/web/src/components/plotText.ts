/**
 * Words the API draws inside a figure (axis titles, line labels) in the
 * interface language. Unknown text is kept as sent.
 */
type Rec = Record<string, unknown>;
type Tr = (key: string, options?: Record<string, unknown>) => string;

const isRec = (v: unknown): v is Rec => !!v && typeof v === 'object' && !Array.isArray(v);

/** Translate one piece of figure text; `null` when it is not a known phrase. */
export function plotPhrase(text: string, t: Tr): string | null {
  const known: Record<string, string> = {
    'Anomaly score': 'plotText.anomalyScore',
    Count: 'plotText.count',
  };
  if (known[text]) return t(known[text]);
  const m = /^threshold = (.+)$/.exec(text);
  return m ? t('plotText.threshold', { value: m[1] }) : null;
}

function axisTitle(axis: unknown, t: Tr): unknown {
  if (!isRec(axis) || axis.title == null) return axis;
  const title = axis.title;
  if (typeof title === 'string') return { ...axis, title: plotPhrase(title, t) ?? title };
  if (isRec(title) && typeof title.text === 'string') {
    return { ...axis, title: { ...title, text: plotPhrase(title.text, t) ?? title.text } };
  }
  return axis;
}

/** `layout` with its axis titles and annotation texts translated. */
export function localizeLayout(layout: Rec, t: Tr): Rec {
  const out: Rec = { ...layout };
  for (const key of Object.keys(layout)) {
    if (/^[xy]axis\d*$/.test(key)) out[key] = axisTitle(layout[key], t);
  }
  if (Array.isArray(layout.annotations)) {
    out.annotations = layout.annotations.map((a: unknown) =>
      isRec(a) && typeof a.text === 'string' ? { ...a, text: plotPhrase(a.text, t) ?? a.text } : a,
    );
  }
  return out;
}
