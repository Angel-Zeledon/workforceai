import { describe, expect, it } from 'vitest';
import { readOnlyLoginHint } from './connectionForm.helpers';

describe('readOnlyLoginHint', () => {
  it('asks for a read-only login where the server cannot force a read-only session', () => {
    expect(readOnlyLoginHint('sqlserver')).toMatch(/only read/);
    expect(readOnlyLoginHint('bigquery')).toMatch(/read-only roles/);
    expect(readOnlyLoginHint('snowflake')).toMatch(/only read/);
    expect(readOnlyLoginHint('oracle')).toMatch(/autonomous transactions/);
  });

  it('stays quiet for connectors with an enforced read-only session', () => {
    expect(readOnlyLoginHint('postgres')).toBeUndefined();
    expect(readOnlyLoginHint('mysql')).toBeUndefined();
    expect(readOnlyLoginHint('http')).toBeUndefined();
  });
});
