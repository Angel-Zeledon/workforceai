/** Counts in words with a proper singular/plural («1 agente», «3 agentes»): one place for the lines that sum departments, people and agents. */
export type CountKind = "departments" | "people" | "agents" | "working";
type T = (key: string, vars?: Record<string, string | number>) => string;

export const countLabel = (t: T, kind: CountKind, n: number): string => t(`count.${kind}`, { count: n });
/** «1 departamento · 0 personas · 1 agente», joined with the middle dot. */
export const countsLine = (t: T, parts: [CountKind, number][]): string => parts.map(([k, n]) => countLabel(t, k, n)).join(" · ");
