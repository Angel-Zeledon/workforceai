/** Code a person can paste to repeat a run outside the UI. */

function py(v: unknown, indent = 0): string {
  if (v === null || v === undefined) return 'None';
  if (typeof v === 'boolean') return v ? 'True' : 'False';
  if (typeof v === 'number') return Number.isFinite(v) ? String(v) : 'None';
  if (typeof v === 'string') return JSON.stringify(v);
  if (Array.isArray(v)) return `[${v.map((x) => py(x, indent)).join(', ')}]`;
  if (typeof v === 'object') {
    const e = Object.entries(v as Record<string, unknown>);
    return `{${e.map(([k, x]) => `${JSON.stringify(k)}: ${py(x, indent)}`).join(', ')}}`;
  }
  return 'None';
}

const isIdent = (k: string) => /^[A-Za-z_][A-Za-z0-9_]*$/.test(k);

export function sdkSnippet(origin: string, tool: string, params: Record<string, unknown>): string {
  const args = Object.entries(params).filter(([k]) => isIdent(k));
  const lines = args.map(([k, v]) => `    ${k}=${py(v)},`);
  return [
    'from mlflow_es import Client',
    '',
    `client = Client("${origin}", api_key="pck_...")`,
    `result = client.science.run(`,
    `    "${tool}",`,
    ...lines,
    ')',
    'print(result.metrics)',
  ].join('\n');
}

export function curlSnippet(origin: string, wsId: string, tool: string, params: Record<string, unknown>): string {
  const body = JSON.stringify({ tool, params }).replace(/'/g, `'\\''`);
  return [`curl -X POST "${origin}/api/v1/workspaces/${wsId}/science/run" \\`, `  -H "Authorization: Bearer $MLFLOW_ES_API_KEY" \\`, `  -H "Content-Type: application/json" \\`, `  -d '${body}'`].join('\n');
}

/** Saves a Blob as a file download. */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
