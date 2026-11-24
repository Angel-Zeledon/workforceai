import { AxiosError } from 'axios';
import type { InternalAxiosRequestConfig } from 'axios';
import { afterEach, describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import { errorMessage } from './errors';

function unprocessable(detail: unknown) {
  const config = { headers: {} } as InternalAxiosRequestConfig;
  return new AxiosError('Request failed', 'ERR_BAD_REQUEST', config, null, {
    data: { detail },
    status: 422,
    statusText: '',
    headers: {},
    config,
  });
}

afterEach(() => void i18n.changeLanguage('en'));

describe('422 validation sentences', () => {
  const blankName = [
    { type: 'string_too_short', loc: ['body', 'name'], msg: 'String should have at least 1 character', ctx: { min_length: 1 } },
  ];
  const expiry = [
    { type: 'less_than_equal', loc: ['body', 'expires_in_days'], msg: 'Input should be <= 3650', ctx: { le: 3650 } },
  ];
  const email = [
    { type: 'value_error', loc: ['body', 'email'], msg: 'value is not a valid email address: no @', ctx: {} },
  ];

  it('says which field and what to do, in English', () => {
    expect(errorMessage(unprocessable(blankName))).toBe("Name can't be empty. Type something and try again.");
    expect(errorMessage(unprocessable(expiry))).toBe('Expiry (days) must be 3650 or less.');
    expect(errorMessage(unprocessable(email))).toMatch(/email address.*name@company\.com/);
  });

  it('speaks Spanish with no English left over', async () => {
    await i18n.changeLanguage('es');
    const text = errorMessage(unprocessable(blankName));
    expect(text).toBe('El nombre no puede quedar en blanco. Escribe algo e inténtalo de nuevo.');
    expect(errorMessage(unprocessable(expiry))).toBe('La caducidad (días) debe ser 3650 o menos.');
  });

  it('keeps the generic sentence for an issue it does not know', () => {
    const odd = [{ type: 'weird', loc: ['body', 'name'], msg: 'Odd thing' }];
    expect(errorMessage(unprocessable(odd))).toContain('not valid');
  });
});
