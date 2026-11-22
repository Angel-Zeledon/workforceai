import type { DeploymentEndpoint } from '@/api/types';

export type SnippetLang = 'curl' | 'python' | 'javascript';

/** Placeholder shown until the user pastes (or creates) a real key. */
export const KEY_PLACEHOLDER = 'YOUR_API_KEY';

/** Whether calls to this endpoint carry an `X-API-Key` header. */
export function needsKey(info: Pick<DeploymentEndpoint, 'auth_mode'>): boolean {
  return info.auth_mode !== 'public';
}

/** Origin of an absolute URL (`https://host`), for the SDK's `base_url`. */
export function originOf(url: string): string {
  try {
    return new URL(url).origin;
  } catch {
    return url;
  }
}

function pythonLiteral(v: unknown, indent = 0): string {
  const pad = ' '.repeat(indent);
  if (v === null || v === undefined) return 'None';
  if (typeof v === 'boolean') return v ? 'True' : 'False';
  if (typeof v === 'number' || typeof v === 'string') return JSON.stringify(v);
  if (Array.isArray(v)) {
    if (v.length === 0) return '[]';
    return `[\n${v.map((x) => `${pad}    ${pythonLiteral(x, indent + 4)}`).join(',\n')},\n${pad}]`;
  }
  const entries = Object.entries(v as Record<string, unknown>);
  if (entries.length === 0) return '{}';
  return `{\n${entries
    .map(([k, x]) => `${pad}    ${JSON.stringify(k)}: ${pythonLiteral(x, indent + 4)}`)
    .join(',\n')},\n${pad}}`;
}

/** JSON body safe inside single quotes in a POSIX shell. */
function shellJson(body: unknown): string {
  return JSON.stringify(body, null, 2).split("'").join("'\\''");
}

/** Copy-paste snippets that call the endpoint with the example payload. */
export function buildSnippets(
  info: DeploymentEndpoint,
  apiKey: string | null,
): Record<SnippetLang, string> {
  const key = apiKey ?? KEY_PLACEHOLDER;
  const withKey = needsKey(info);
  const body = info.example_request;
  const rows = body.rows;

  const curl = [
    `curl -X POST '${info.url}' \\`,
    ...(withKey ? [`  -H 'X-API-Key: ${key}' \\`] : []),
    `  -H 'Content-Type: application/json' \\`,
    `  -d '${shellJson(body)}'`,
  ].join('\n');

  const python = [
    'import requests',
    '',
    `url = ${JSON.stringify(info.url)}`,
    ...(withKey ? [`headers = {"X-API-Key": ${JSON.stringify(key)}}`] : []),
    `payload = {"rows": ${pythonLiteral(rows)}}`,
    '',
    `resp = requests.post(url, ${withKey ? 'headers=headers, ' : ''}json=payload, timeout=30)`,
    'resp.raise_for_status()',
    'print(resp.json()["predictions"])',
    '',
    '# Or with the mlflow-es SDK (pip install mlflow-es):',
    'from mlflow_es import Client',
    '',
    `client = Client(${JSON.stringify(originOf(info.url))}${withKey ? `, api_key=${JSON.stringify(key)}` : ''})`,
    `pred = client.deployments.predict(${JSON.stringify(info.endpoint_slug)}, ${pythonLiteral(rows)})`,
    'print(pred.values)',
  ].join('\n');

  const javascript = [
    `const resp = await fetch(${JSON.stringify(info.url)}, {`,
    `  method: 'POST',`,
    `  headers: {`,
    ...(withKey ? [`    'X-API-Key': ${JSON.stringify(key)},`] : []),
    `    'Content-Type': 'application/json',`,
    `  },`,
    `  body: JSON.stringify(${JSON.stringify(body, null, 2).split('\n').join('\n  ')}),`,
    `});`,
    `if (!resp.ok) throw new Error(await resp.text());`,
    `const { predictions } = await resp.json();`,
    `console.log(predictions);`,
  ].join('\n');

  return { curl, python, javascript };
}
