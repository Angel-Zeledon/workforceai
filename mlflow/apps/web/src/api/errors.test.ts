import { AxiosError } from 'axios';
import type { InternalAxiosRequestConfig } from 'axios';
import { afterEach, describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import { errorMessage, localizeError, parseApiError } from './errors';

function ax(status: number, data: unknown) {
  const config = { headers: {} } as InternalAxiosRequestConfig;
  return new AxiosError('Request failed', 'ERR_BAD_REQUEST', config, null, {
    data,
    status,
    statusText: '',
    headers: {},
    config,
  });
}

afterEach(() => void i18n.changeLanguage('en'));

describe('API error codes', () => {
  const grid = {
    detail: "model 'rbfsvm' tuning: grid search would try 10002 combinations (limit 500); use random search",
    code: 'tuning_grid_too_large',
    params: { model_id: 'rbfsvm', combinations: 10002, limit: 500 },
  };

  it('renders the code in English with its params', () => {
    expect(errorMessage(ax(422, grid))).toBe(
      "Tuning for model 'rbfsvm': a grid search would try 10002 combinations (the limit is 500). Use random search or fix more parameters manually.",
    );
  });

  it('explains a demo limit in the interface language, never as a missing permission', async () => {
    const body = (reason?: string, extra = {}) =>
      ax(403, { detail: { code: 'demo_restricted', message: 'Demo accounts cannot', reason, ...extra } });
    await i18n.changeLanguage('es');
    expect(errorMessage(body('keys'))).toBe(
      'Las claves de API no están incluidas en la demo. Crea una cuenta para usar la API.',
    );
    expect(errorMessage(body('dataset_limit', { limit: 5 }))).toContain('como máximo 5 conjuntos');
    expect(errorMessage(body())).toBe('Esto no está incluido en la demo.');
  });

  it('renders the same code in Spanish', async () => {
    await i18n.changeLanguage('es');
    const msg = errorMessage(ax(422, grid));
    expect(msg).toContain('10002');
    expect(msg).toContain('rbfsvm');
    expect(msg).not.toContain('grid search would try');
  });

  it('falls back to a generic sentence plus the server text for unknown codes', () => {
    const l = localizeError(ax(404, { detail: 'brand new thing', code: 'not_in_the_catalogue' }));
    expect(l.known).toBe(false);
    expect(l.message).toBe('We could not find what you asked for.');
    expect(l.details).toBe('brand new thing');
  });

  it('reads the legacy structured detail ({code, message})', () => {
    const p = parseApiError(ax(403, { detail: { code: 'email_unverified', message: 'x' } }));
    expect(p.code).toBe('email_unverified');
    expect(errorMessage(ax(403, { detail: { code: 'email_unverified', message: 'x' } }))).toBe(
      'Verify your email address to continue.',
    );
  });

  it('joins array params', () => {
    const msg = errorMessage(
      ax(422, { detail: 'x', code: 'status_must_be_one_of_alert_statuses', params: { alert_statuses: ['open', 'resolved'] } }),
    );
    expect(msg).toContain('open, resolved');
  });

  it('keeps the server reason next to a catch-all code', async () => {
    const err = ax(422, { detail: 'only SELECT statements are allowed', code: 'invalid_request', params: {} });
    await i18n.changeLanguage('es');
    const l = localizeError(err);
    expect(l.known).toBe(false);
    expect(l.details).toBe('only SELECT statements are allowed');
    expect(errorMessage(err)).toContain('only SELECT statements are allowed');
  });

  it('names the field of a coded validation error', async () => {
    const err = ax(422, {
      detail: [{ type: 'string_too_long', loc: ['body', 'name'], msg: 'String should have at most 128 characters' }],
      code: 'field_too_long',
      params: { field: 'name', max_length: 128 },
    });
    await i18n.changeLanguage('es');
    expect(errorMessage(err)).toBe("'name' es demasiado largo: usa como máximo 128 caracteres.");
  });
});
