/** Copy-paste calls for an endpoint (curl, Python, JavaScript). */
export function snippets(origin: string, name: string, wsId: string) {
  const base = `${origin}/llm/v1`;
  const curl = `curl ${base}/chat/completions \\
  -H "Authorization: Bearer $MLFLOW_ES_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"model": "${name}", "messages": [{"role": "user", "content": "Hello"}]}'`;
  const python = `import os, requests

r = requests.post(
    "${base}/chat/completions",
    headers={"Authorization": f"Bearer {os.environ['MLFLOW_ES_KEY']}"},
    json={"model": "${name}", "messages": [{"role": "user", "content": "Hello"}]},
    timeout=120,
)
r.raise_for_status()
print(r.json()["choices"][0]["message"]["content"])`;
  const js = `const res = await fetch("${base}/chat/completions", {
  method: "POST",
  headers: {
    Authorization: \`Bearer \${process.env.MLFLOW_ES_KEY}\`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    model: "${name}",
    messages: [{ role: "user", content: "Hello" }],
  }),
});
const data = await res.json();
console.log(data.choices[0].message.content);`;
  return { base, curl, python, js, wsId };
}
