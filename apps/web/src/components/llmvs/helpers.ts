/** Hooks and snippet builders of the LLM-vs-classic panel. */
import { useQuery } from '@tanstack/react-query';
import { llmVsApi } from '@/api/llmVs';

export function useLlmVs(runId: string) {
  return useQuery({
    queryKey: ['llm-vs', 'run', runId],
    queryFn: () => llmVsApi.comparison(runId),
    refetchInterval: (q) => {
      const d = q.state.data;
      if (!d || !d.has_candidates) return false;
      return d.status === 'running' || d.classic_status !== 'done' ? 3000 : false;
    },
  });
}

/** The labels block and a `$TEXT` placeholder, filled into the zero-shot user message. */
export function userMessage(zeroShotUser: string, labels: string[]): string {
  return zeroShotUser
    .replace('- <label 1>\n- <label 2>', labels.map((l) => `- ${l}`).join('\n'))
    .replace('<the text to classify>', '$TEXT');
}

export function callSnippet(
  origin: string,
  alias: string,
  system: string,
  zeroShotUser: string,
  labels: string[],
): { curl: string; python: string } {
  const messages = [
    { role: 'system', content: system },
    { role: 'user', content: userMessage(zeroShotUser, labels) },
  ];
  const body = JSON.stringify({ model: alias, temperature: 0, max_tokens: 40, messages }, null, 2);
  const curl = `curl ${origin}/llm/v1/chat/completions \\
  -H "Authorization: Bearer $MLFLOW_ES_KEY" \\
  -H "Content-Type: application/json" \\
  -d '${body.replace(/'/g, "'\\''")}'`;
  const python = `import json, os, requests

TEXT = "..."  # the text to classify
messages = ${JSON.stringify(messages, null, 4).replace(/\$TEXT/g, '" + TEXT + "')}
r = requests.post(
    "${origin}/llm/v1/chat/completions",
    headers={"Authorization": f"Bearer {os.environ['MLFLOW_ES_KEY']}"},
    json={"model": "${alias}", "temperature": 0, "max_tokens": 40, "messages": messages},
    timeout=120,
)
r.raise_for_status()
print(json.loads(r.json()["choices"][0]["message"]["content"])["label"])`;
  return { curl, python };
}
