import { describe, expect, it } from 'vitest';
import type { DeploymentEndpoint } from '@/api/types';
import { buildSnippets, KEY_PLACEHOLDER, originOf } from './endpoint.helpers';

function info(over: Partial<DeploymentEndpoint> = {}): DeploymentEndpoint {
  return {
    deployment_id: 'd-1',
    endpoint_slug: 'churn-prod',
    status: 'active',
    url: 'https://app.mlflow.es/api/v1/deployments/churn-prod/predict',
    method: 'POST',
    auth_mode: 'api-key',
    auth_header: 'X-API-Key',
    required_scope: 'predict',
    cors: true,
    openapi_url: 'https://app.mlflow.es/api/v1/openapi.json',
    docs_url: 'https://app.mlflow.es/api/docs',
    columns: [{ name: 'tenure', dtype: 'int64' }],
    target: 'churned',
    example_request: { rows: [{ tenure: 12, plan: "it's", active: true }] },
    ...over,
  };
}

describe('buildSnippets', () => {
  it('uses the placeholder key and the absolute URL in every snippet', () => {
    const s = buildSnippets(info(), null);
    for (const text of Object.values(s)) {
      expect(text).toContain('https://app.mlflow.es/api/v1/deployments/churn-prod/predict');
      expect(text).toContain(KEY_PLACEHOLDER);
    }
    expect(s.python).toContain('from mlflow_es import Client');
    expect(s.python).toContain('"active": True');
    expect(s.javascript).toContain('fetch(');
  });

  it('embeds a freshly created key and escapes quotes for the shell', () => {
    const s = buildSnippets(info(), 'pck_abc');
    expect(s.curl).toContain('X-API-Key: pck_abc');
    expect(s.curl).toContain("it'\\''s");
  });

  it('sends no credential header for a public deployment', () => {
    const s = buildSnippets(info({ auth_mode: 'public' }), null);
    for (const text of Object.values(s)) expect(text).not.toContain('X-API-Key');
    expect(s.python).not.toContain('api_key');
  });

  it('derives the SDK base url from the endpoint url', () => {
    expect(originOf('https://x.test/api/v1/a')).toBe('https://x.test');
  });
});
