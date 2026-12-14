import type { DeploymentEndpoint } from '@/api/types';
import { modelComment } from '@/components/deploy/modelIdentity';

export type SnippetLang = 'curl' | 'python' | 'javascript';

/** Placeholder shown until the user pastes (or creates) a real key. */
export const KEY_PLACEHOLDER = 'YOUR_API_KEY';

/** Whether calls to this endpoint carry an `X-API-Key` header. */
export function needsKey(info: Pick<DeploymentEndpoint, 'auth_mode'>): boolean {
  return info.auth_mode !== 'public';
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
  if (info.input_kind === 'image') return buildImageSnippets(info, apiKey);
  const key = apiKey ?? KEY_PLACEHOLDER;
  const withKey = needsKey(info);
  const body = info.example_request as { rows: Record<string, unknown>[] };
  const rows = body.rows;

  const who = modelComment(info.model);
  const curl = [
    ...(who ? [`# Model: ${who}`] : []),
    `curl -X POST '${info.url}' \\`,
    ...(withKey ? [`  -H 'X-API-Key: ${key}' \\`] : []),
    `  -H 'Content-Type: application/json' \\`,
    `  -d '${shellJson(body)}'`,
  ].join('\n');

  const python = [
    ...(who ? [`# Model: ${who}`] : []),
    'import requests',
    '',
    `url = ${JSON.stringify(info.url)}`,
    ...(withKey ? [`headers = {"X-API-Key": ${JSON.stringify(key)}}`] : []),
    `payload = {"rows": ${pythonLiteral(rows)}}`,
    '',
    `resp = requests.post(url, ${withKey ? 'headers=headers, ' : ''}json=payload, timeout=30)`,
    'resp.raise_for_status()',
    'out = resp.json()',
    'print(out["predictions"])',
    'print(out.get("model"))  # which model answered',
  ].join('\n');

  const javascript = [
    ...(who ? [`// Model: ${who}`] : []),
    `const resp = await fetch(${JSON.stringify(info.url)}, {`,
    `  method: 'POST',`,
    `  headers: {`,
    ...(withKey ? [`    'X-API-Key': ${JSON.stringify(key)},`] : []),
    `    'Content-Type': 'application/json',`,
    `  },`,
    `  body: JSON.stringify(${JSON.stringify(body, null, 2).split('\n').join('\n  ')}),`,
    `});`,
    `if (!resp.ok) throw new Error(await resp.text());`,
    `const { predictions, model } = await resp.json();`,
    `console.log(predictions, model);`,
  ].join('\n');

  return { curl, python, javascript };
}

/** Whether this deployment takes photos instead of table rows. */
export function isImageEndpoint(info: Pick<DeploymentEndpoint, 'input_kind'> | undefined | null): boolean {
  return info?.input_kind === 'image';
}

/** Snippets that send a photo as a file (multipart), with the right credential header. */
export function buildImageSnippets(
  info: DeploymentEndpoint,
  apiKey: string | null,
): Record<SnippetLang, string> {
  const key = apiKey ?? KEY_PLACEHOLDER;
  const withKey = needsKey(info);
  const who = modelComment(info.model);

  const curl = [
    ...(who ? [`# Model: ${who}`] : []),
    `curl -X POST '${info.url}' \\`,
    ...(withKey ? [`  -H 'X-API-Key: ${key}' \\`] : []),
    `  -F "file=@photo.jpg"`,
  ].join('\n');

  const python = [
    ...(who ? [`# Model: ${who}`] : []),
    'import requests',
    '',
    `url = ${JSON.stringify(info.url)}`,
    ...(withKey ? [`headers = {"X-API-Key": ${JSON.stringify(key)}}`] : []),
    '',
    'with open("photo.jpg", "rb") as f:',
    `    resp = requests.post(url, ${withKey ? 'headers=headers, ' : ''}files={"file": f}, timeout=60)`,
    'resp.raise_for_status()',
    'out = resp.json()',
    'print(out["predictions"])',
    'print(out.get("model"))  # which model answered',
  ].join('\n');

  const javascript = [
    ...(who ? [`// Model: ${who}`] : []),
    `// photo: a File from <input type="file">`,
    `const form = new FormData();`,
    `form.append('file', photo);`,
    `const resp = await fetch(${JSON.stringify(info.url)}, {`,
    `  method: 'POST',`,
    ...(withKey ? [`  headers: { 'X-API-Key': ${JSON.stringify(key)} },`] : []),
    `  body: form, // the browser sets the Content-Type`,
    `});`,
    `if (!resp.ok) throw new Error(await resp.text());`,
    `const { predictions, model } = await resp.json();`,
    `console.log(predictions, model);`,
  ].join('\n');

  return { curl, python, javascript };
}
