/** Copy-paste configuration that connects a coding agent to the hosted MCP server. */

export type EditorClient = 'claude' | 'cursor' | 'vscode';

export const EDITOR_CLIENTS: readonly EditorClient[] = ['claude', 'cursor', 'vscode'];

/** Scopes the editor's key needs: look things up, train and deploy, call endpoints. */
export const EDITOR_KEY_SCOPES = ['read', 'write', 'predict'] as const;

export const PLACEHOLDER_KEY = 'YOUR_API_KEY';
const SERVER_NAME = 'mlflow-es';

/** Where the hosted server lives for the site the user is on. */
export function mcpUrl(origin: string): string {
  return `${origin.replace(/\/+$/, '')}/mcp`;
}

export interface EditorConfig {
  /** File the text goes into, or null for a command. */
  file: string | null;
  text: string;
}

export function editorConfig(client: EditorClient, url: string, key: string | null): EditorConfig {
  const bearer = `Bearer ${key ?? PLACEHOLDER_KEY}`;
  if (client === 'claude') {
    return {
      file: null,
      text: `claude mcp add --transport http ${SERVER_NAME} ${url} --header "Authorization: ${bearer}"`,
    };
  }
  if (client === 'cursor') {
    return {
      file: '.cursor/mcp.json',
      text: JSON.stringify({ mcpServers: { [SERVER_NAME]: { url, headers: { Authorization: bearer } } } }, null, 2),
    };
  }
  return {
    file: '.vscode/mcp.json',
    text: JSON.stringify(
      { servers: { [SERVER_NAME]: { type: 'http', url, headers: { Authorization: bearer } } } },
      null,
      2,
    ),
  };
}
