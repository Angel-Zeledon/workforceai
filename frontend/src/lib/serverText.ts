/** Server explanations travel as a stable key plus the values that go into the sentence (args, in order); the screen writes the
 * sentence in the person's language with trOrKey(prefix + key, fallback, argVars(args)). The sentence placeholders are {a} {b} {c} {d} {e}. */
export type TextVars = Record<string, string>;

const NAMES = ["a", "b", "c", "d", "e"];

export function argVars(args?: readonly (string | number)[] | null): TextVars {
  const out: TextVars = {};
  NAMES.forEach((n, i) => { out[n] = args && args[i] !== undefined ? String(args[i]) : ""; });
  return out;
}

/** The i18n key of a server code under a prefix ("dtp.item." + "required_missing"). An empty code gives the prefix alone, which has no text
 * and so reaches the fallback phrase. */
export const codeKey = (prefix: string, code?: string | null): string => `${prefix}${(code ?? "").replace(/[^\w]/g, "")}`;
