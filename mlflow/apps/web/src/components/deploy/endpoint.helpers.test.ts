import { describe, expect, it } from 'vitest';
import type { DeploymentEndpoint } from '@/api/types';
import { buildSnippets, KEY_PLACEHOLDER } from './endpoint.helpers';

function info(over: Partial<DeploymentEndpoint> = {}): DeploymentEndpoint {
  return {
    deployment_id: 'd-1',
    endpoint_slug: 'churn-prod',
    status: 'active',
    url: 'https://labs.mymlflow.com/api/v1/deployments/churn-prod/predict',
    method: 'POST',
    auth_mode: 'api-key',
    auth_header: 'X-API-Key',
    required_scope: 'predict',
    cors: true,
    openapi_url: 'https://labs.mymlflow.com/api/v1/openapi.json',
    docs_url: 'https://labs.mymlflow.com/api/docs',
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
      expect(text).toContain('https://labs.mymlflow.com/api/v1/deployments/churn-prod/predict');
      expect(text).toContain(KEY_PLACEHOLDER);
    }
    expect(s.python).toContain('import requests');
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
    expect(s.python).not.toContain('headers');
  });
});

describe('buildSnippets for a photo classifier', () => {
  const img = (over: Partial<DeploymentEndpoint> = {}) =>
    info({
      input_kind: 'image',
      url: 'https://labs.mymlflow.com/api/v1/deployments/shoes/predict-image',
      columns: [],
      example_request: { images: [{ name: 'photo.jpg', base64: '<b64>' }] },
      ...over,
    });

  it('sends the photo as a file with the key header', () => {
    const s = buildSnippets(img(), 'pck_1');
    expect(s.curl).toContain('predict-image');
    expect(s.curl).toContain("X-API-Key: pck_1");
    expect(s.curl).toContain('-F "file=@photo.jpg"');
    expect(s.curl).not.toContain('Content-Type: application/json');
    expect(s.python).toContain('files={"file": f}');
    expect(s.python).toContain('headers=headers');
    expect(s.javascript).toContain('new FormData()');
    expect(s.javascript).toContain("'X-API-Key': \"pck_1\"");
    expect(s.javascript).not.toContain("'Content-Type'");
  });

  it('uses the placeholder key until one is created', () => {
    const s = buildSnippets(img(), null);
    for (const text of Object.values(s)) expect(text).toContain(KEY_PLACEHOLDER);
  });

  it('sends no credential for a public deployment', () => {
    const s = buildSnippets(img({ auth_mode: 'public' }), null);
    for (const text of Object.values(s)) expect(text).not.toContain('X-API-Key');
    expect(s.python).not.toContain('headers');
    expect(s.python).toContain('files={"file": f}');
  });
});
