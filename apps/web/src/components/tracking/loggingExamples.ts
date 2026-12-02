/** Copy-paste HTTP examples (curl, Python requests, JavaScript fetch). */
export function loggingExamples(origin: string, experimentId: string, runId?: string) {
  const api = `${origin}/api/v1/tracking`;
  const run = runId ?? '<run_id>';
  const curl = [
    `curl -X POST ${api}/runs \\`,
    `  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \\`,
    `  -d '{"experiment_id": "${experimentId}", "name": "baseline", "params": {"lr": 0.1}}'`,
    ``,
    `curl -X POST ${api}/runs/${run}/metrics \\`,
    `  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \\`,
    `  -d '{"metrics": [{"key": "loss", "value": 0.42, "step": 1}]}'`,
    ``,
    `curl -X PUT ${api}/runs/${run}/files/model.onnx \\`,
    `  -H "X-API-Key: $KEY" --data-binary @model.onnx`,
    ``,
    `curl -X POST ${api}/runs/${run}/finish \\`,
    `  -H "X-API-Key: $KEY" -H "Content-Type: application/json" -d '{"status": "succeeded"}'`,
  ].join('\n');
  const python = [
    `import requests`,
    ``,
    `API = "${api}"`,
    `H = {"X-API-Key": KEY}`,
    `run = requests.post(f"{API}/runs", headers=H, json={`,
    `    "experiment_id": "${experimentId}", "name": "baseline", "params": {"lr": 0.1},`,
    `}).json()`,
    `for step, loss in enumerate(losses):`,
    `    requests.post(f"{API}/runs/{run['id']}/metrics", headers=H,`,
    `                  json={"metrics": [{"key": "loss", "value": loss, "step": step}]})`,
    `with open("model.onnx", "rb") as f:`,
    `    requests.put(f"{API}/runs/{run['id']}/files/model.onnx", headers=H, data=f)`,
    `requests.post(f"{API}/runs/{run['id']}/finish", headers=H, json={"status": "succeeded"})`,
  ].join('\n');
  const js = [
    `const API = "${api}";`,
    `const H = { "X-API-Key": KEY, "Content-Type": "application/json" };`,
    `const run = await (await fetch(\`\${API}/runs\`, {`,
    `  method: "POST", headers: H,`,
    `  body: JSON.stringify({ experiment_id: "${experimentId}", name: "baseline" }),`,
    `})).json();`,
    `await fetch(\`\${API}/runs/\${run.id}/metrics\`, {`,
    `  method: "POST", headers: H,`,
    `  body: JSON.stringify({ metrics: [{ key: "loss", value: 0.42, step: 1 }] }),`,
    `});`,
    `await fetch(\`\${API}/runs/\${run.id}/finish\`, {`,
    `  method: "POST", headers: H, body: JSON.stringify({ status: "succeeded" }),`,
    `});`,
  ].join('\n');
  return { curl, python, js };
}
