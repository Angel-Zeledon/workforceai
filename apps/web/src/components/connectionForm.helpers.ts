import { useQuery } from '@tanstack/react-query';
import { connectionsApi } from '@/api/endpoints';

export type ConfigField = {
  key: string;
  label: string;
  placeholder?: string;
  type?: 'text' | 'number';
};

export const KIND_SCHEMAS: Record<string, ConfigField[]> = {
  postgres: [
    { key: 'host', label: 'Host', placeholder: 'localhost' },
    { key: 'port', label: 'Port', placeholder: '5432', type: 'number' },
    { key: 'database', label: 'Database', placeholder: 'pycaret' },
    { key: 'user', label: 'User', placeholder: 'pycaret' },
    { key: 'schema', label: 'Schema (default: public)', placeholder: 'public' },
  ],
  redshift: [
    { key: 'host', label: 'Host', placeholder: 'cluster.example.redshift.amazonaws.com' },
    { key: 'port', label: 'Port', placeholder: '5439', type: 'number' },
    { key: 'database', label: 'Database', placeholder: 'dev' },
    { key: 'user', label: 'User', placeholder: 'awsuser' },
    { key: 'schema', label: 'Schema (default: public)', placeholder: 'public' },
  ],
  mysql: [
    { key: 'host', label: 'Host', placeholder: 'localhost' },
    { key: 'port', label: 'Port', placeholder: '3306', type: 'number' },
    { key: 'database', label: 'Database', placeholder: 'pycaret' },
    { key: 'user', label: 'User', placeholder: 'root' },
  ],
  sqlserver: [
    { key: 'host', label: 'Host', placeholder: 'localhost' },
    { key: 'port', label: 'Port', placeholder: '1433', type: 'number' },
    { key: 'database', label: 'Database', placeholder: 'pycaret' },
    { key: 'user', label: 'User', placeholder: 'sa' },
  ],
  oracle: [
    { key: 'host', label: 'Host', placeholder: 'localhost' },
    { key: 'port', label: 'Port', placeholder: '1521', type: 'number' },
    { key: 'service_name', label: 'Service name', placeholder: 'ORCLPDB1' },
    { key: 'user', label: 'User', placeholder: 'system' },
    { key: 'schema', label: 'Schema (optional)' },
  ],
  snowflake: [
    { key: 'account', label: 'Account', placeholder: 'org-account' },
    { key: 'user', label: 'User' },
    { key: 'database', label: 'Database' },
    { key: 'schema', label: 'Schema', placeholder: 'PUBLIC' },
  ],
  bigquery: [
    { key: 'project_id', label: 'Project ID', placeholder: 'my-project' },
    { key: 'dataset', label: 'Dataset' },
  ],
  http: [
    { key: 'url', label: 'URL', placeholder: 'https://api.example.com/items' },
    { key: 'records_path', label: 'Records path', placeholder: 'data.items' },
  ],
  // CSV uploads don't need a connection — they're DataSources directly.
  csv_upload: [{ key: 'path', label: 'URI', placeholder: 'file:///path/to.csv' }],
};

const KIND_LABELS: Record<string, string> = {
  postgres: 'PostgreSQL',
  mysql: 'MySQL',
  sqlserver: 'SQL Server',
  oracle: 'Oracle',
  redshift: 'Amazon Redshift',
  snowflake: 'Snowflake',
  bigquery: 'BigQuery',
  http: 'HTTP JSON API',
  csv_upload: 'CSV file (URI)',
};

export function kindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? kind;
}

/** Kinds that authenticate with a stored secret. */
export function kindUsesSecret(kind: string): boolean {
  return kind !== 'http' && kind !== 'csv_upload';
}

/** BigQuery's secret is a service-account JSON key and is optional: without
 *  one the server falls back to its own Google credentials. */
export function secretIsOptional(kind: string): boolean {
  return kind === 'bigquery';
}

export function secretLabel(kind: string): string {
  return kind === 'bigquery' ? 'Service-account key (JSON)' : 'Password';
}

/** Least-privilege advice for connectors whose sessions the server cannot
 *  force read-only (SQL queries on them rely on the login's own rights). */
export function readOnlyLoginHint(kind: string): string | undefined {
  if (kind === 'sqlserver')
    return 'Use a login that can only read (for example db_datareader). SQL Server has no read-only session the server can enforce.';
  if (kind === 'bigquery')
    return 'Use a service account with read-only roles (BigQuery Data Viewer and Job User). BigQuery has no read-only session the server can enforce.';
  if (kind === 'snowflake')
    return 'Use a role that can only read. Snowflake has no read-only session the server can enforce.';
  if (kind === 'oracle')
    return 'Use a user that can only read, with no EXECUTE on packages such as UTL_HTTP or HTTPURITYPE. A read-only transaction does not stop functions declared as autonomous transactions.';
  return undefined;
}

/** Secret `kind` stored for a new credential of this connector. */
export function secretKindFor(kind: string): string {
  return kind === 'bigquery' ? 'opaque' : 'db_password';
}

export function useMaturity(): (kind: string) => string | undefined {
  const kinds = useQuery({
    queryKey: ['datasource-kinds'],
    queryFn: () => connectionsApi.kinds(),
    staleTime: Infinity,
  });
  return (kind) => kinds.data?.catalogue.find((c) => c.kind === kind)?.maturity;
}

/** Turn the string form values into the typed config the API expects. */
export function buildConnectionConfig(
  kind: string,
  values: Record<string, string>,
): Record<string, unknown> {
  const cfg: Record<string, unknown> = {};
  for (const f of KIND_SCHEMAS[kind] ?? []) {
    const raw = values[f.key];
    if (raw === undefined || raw === '') continue;
    cfg[f.key] = f.type === 'number' ? Number(raw) : raw;
  }
  return cfg;
}

