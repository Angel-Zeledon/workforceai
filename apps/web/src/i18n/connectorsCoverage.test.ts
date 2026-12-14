import { describe, expect, it } from 'vitest';
import fixture from '@/api/connectorCatalog.fixture.json';
import { CONNECTION_TEST_ERROR_CODES } from '@/components/connectionTestError';
import { en, es } from '@/i18n/resources';

type Spec = { fields: { key: string }[]; options: { key: string }[]; secret: string };
type Catalog = { connectors: Spec[] };

// The parent adds a snapshot of the real server catalogue; the test follows it when present.
const snapshots = import.meta.glob('@/api/connectorCatalog.snapshot.json', { eager: true, import: 'default' });
const catalogs: [string, Catalog][] = [
  ['fixture', fixture as unknown as Catalog],
  ...Object.entries(snapshots).map(([k, v]) => [k, v as Catalog] as [string, Catalog]),
];

const COMMON_OPTION_KEYS = ['limit', 'sample_size', 'incremental_key', 'incremental_unique_key', 'incremental_full'];

describe.each(['en', 'es'] as const)('connector help catalogue (%s)', (lang) => {
  const help = ({ en, es }[lang].help as unknown as Record<string, Record<string, { title?: string; body?: string }>>)
    .connectors;

  it.each(catalogs)('has an entry for every field, option and secret of %s', (_name, cat) => {
    const keys = new Set<string>(COMMON_OPTION_KEYS);
    for (const s of cat.connectors) {
      s.fields.forEach((f) => keys.add(f.key));
      s.options.forEach((f) => keys.add(f.key));
      if (s.secret !== 'none') keys.add(`secret_${s.secret}`);
    }
    const missing = [...keys].filter((k) => !help[k]?.title || !help[k]?.body);
    expect(missing).toEqual([]);
  });

  it('has the concept entries', () => {
    for (const k of [
      'schema_browser', 'sample_schema', 'incremental_key', 'incremental_unique_key', 'incremental_full',
      'group_files', 'group_databases', 'group_aws', 'group_azure', 'group_google', 'group_nosql',
      'group_warehouses', 'group_apis', 'table_target', 'collection_target', 'database_file',
    ]) {
      expect(help[k]?.title, k).toBeTruthy();
    }
  });
});

describe('connector strings', () => {
  const keysOf = (o: unknown, p = ''): string[] =>
    Object.entries(o as Record<string, unknown>).flatMap(([k, v]) =>
      typeof v === 'object' && v !== null ? keysOf(v, `${p}${k}.`) : [`${p}${k}`],
    );

  it('connectors namespace and help area have the same keys in en and es', () => {
    expect(keysOf(es.connectors).sort()).toEqual(keysOf(en.connectors).sort());
    const h = (l: typeof en | typeof es) => (l.help as unknown as Record<string, unknown>).connectors;
    expect(keysOf(h(es)).sort()).toEqual(keysOf(h(en)).sort());
  });

  it('every connection-test error code is explained in en and es', () => {
    for (const code of CONNECTION_TEST_ERROR_CODES) {
      expect((en.settings.connections.testError as Record<string, string>)[code], `en ${code}`).toBeTruthy();
      expect((es.settings as unknown as typeof en.settings).connections.testError[code as never], `es ${code}`).toBeTruthy();
    }
  });

  it('the new API error codes and the connections usage row are translated', () => {
    for (const lang of [en, es] as const) {
      const codes = (lang.errors as unknown as { codes: Record<string, string> }).codes;
      for (const c of ['connection_limit', 'connector_option_too_long', 'database_file_not_valid', 'database_file_kind_unsupported']) {
        expect(codes[c], c).toBeTruthy();
      }
      expect((lang.settings as unknown as typeof en.settings).usagePlan.usageLabels.connections).toBeTruthy();
      expect((lang.help as unknown as Record<string, Record<string, unknown>>).workspace.quotaConnections).toBeTruthy();
    }
  });

  it('never uses plan, upgrade or contact-sales wording in the new limit messages', () => {
    for (const lang of [en, es] as const) {
      const codes = (lang.errors as unknown as { codes: Record<string, string> }).codes;
      expect(codes.connection_limit).not.toMatch(/upgrade|actualiza|contact|contacta|\bplan\b/i);
    }
  });
});
