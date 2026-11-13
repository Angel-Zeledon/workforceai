import { describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import { readOnlyLoginHint } from './connectionForm.helpers';

const hint = (kind: string) => {
  const key = readOnlyLoginHint(kind);
  return key ? i18n.t(key, { ns: 'settings' }) : undefined;
};

describe('readOnlyLoginHint', () => {
  it('asks for a read-only login where the server cannot force a read-only session', () => {
    expect(hint('sqlserver')).toMatch(/only read/);
    expect(hint('bigquery')).toMatch(/read-only roles/);
    expect(hint('snowflake')).toMatch(/only read/);
    expect(hint('oracle')).toMatch(/autonomous transactions/);
  });

  it('stays quiet for connectors with an enforced read-only session', () => {
    expect(readOnlyLoginHint('postgres')).toBeUndefined();
    expect(readOnlyLoginHint('mysql')).toBeUndefined();
    expect(readOnlyLoginHint('http')).toBeUndefined();
  });
});
