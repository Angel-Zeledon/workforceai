import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { connectionsApi } from '@/api/endpoints';
import type { HelpId } from '@/components/ui/HelpTip';
import type settingsEn from '@/i18n/locales/en/settings.json';

/** Field-label key under `settings:connectionForm.fields`. */
export type ConfigFieldLabel = keyof (typeof settingsEn)['connectionForm']['fields'];

export type ConfigField = {
  key: string;
  /** Rendered as `t(`connectionForm.fields.${label}`)` (ns `settings`). */
  label: ConfigFieldLabel;
  placeholder?: string;
  type?: 'text' | 'number' | 'select';
  /** HelpTip next to the label (optional advanced fields explain themselves). */
  help?: HelpId;
};

/** Store and CRM connectors: read with the customer's own key, no data science needed. */
export const STORE_KINDS = ['shopify', 'woocommerce', 'hubspot', 'klaviyo', 'holded'] as const;
export type StoreKind = (typeof STORE_KINDS)[number];

export function isStoreKind(kind: string): kind is StoreKind {
  return (STORE_KINDS as readonly string[]).includes(kind);
}

/** The SSL choices of a database connection (values of `ssl_mode`). */
export const SSL_MODES = ['', 'require', 'verify'] as const;

/** How a Shopify connection signs in (values of `auth`): '' = a Dev Dashboard app of the
 *  merchant's own organisation (client ID and secret) or an existing admin token;
 *  'oauth' = an agency app authorized on a client's store. */
export const SHOPIFY_AUTH_MODES = ['', 'oauth'] as const;

/** How a Google Sheets connection signs in (values of `auth`; '' = anyone with the link). */
export const SHEETS_AUTH_MODES = ['', 'api_key', 'service_account'] as const;
export type SheetsAuthMode = 'link' | 'api_key' | 'service_account';

/** The sign-in mode of a Google Sheets connection form (blank = link). */
export function sheetsAuthMode(values: Record<string, string>): SheetsAuthMode {
  const a = values.auth ?? '';
  return a === 'api_key' || a === 'service_account' ? a : 'link';
}

/** Object storage: the S3 flavour (values of `provider`; '' = AWS). */
export const OBJECT_PROVIDERS = ['', 'minio', 'r2', 'wasabi', 'other'] as const;
/** How a bucket path is read (values of `format`; '' = detect from the extension). */
export const OBJECT_FORMATS = ['', 'csv', 'parquet', 'json', 'jsonl', 'excel', 'delta'] as const;
/** Whether the connection may write files back (values of `allow_write`; '' = read only). */
export const OBJECT_WRITE_MODES = ['', 'true'] as const;

type SelectLabel =
  | `connectionForm.shopifyAuthModes.${'app' | 'oauth'}`
  | `connectionForm.sheetsAuthModes.${'link' | 'api_key' | 'service_account'}`
  | `connectionForm.sslModes.${'default' | 'require' | 'verify'}`
  | `connectionForm.providers.${'aws' | 'minio' | 'r2' | 'wasabi' | 'other'}`
  | `connectionForm.formats.${'auto' | 'csv' | 'parquet' | 'json' | 'jsonl' | 'excel' | 'delta'}`
  | `connectionForm.writeModes.${'readOnly' | 'write'}`;

/** Values, option label keys (ns `settings`) and help id of a select field. */
export function selectChoices(key: string, kind?: string): {
  help: 'data.shopifyAuth' | 'bidata.sheetsAuth' | 'data.sslMode' | 'data.objectProvider' | 'data.objectFormat' | 'data.allowWrite';
  options: { value: string; label: SelectLabel }[];
} {
  if (key === 'auth' && kind === 'google_sheets') {
    return {
      help: 'bidata.sheetsAuth',
      options: SHEETS_AUTH_MODES.map((m) => ({
        value: m,
        label: `connectionForm.sheetsAuthModes.${m || 'link'}` as const,
      })),
    };
  }
  if (key === 'auth') {
    return {
      help: 'data.shopifyAuth',
      options: SHOPIFY_AUTH_MODES.map((m) => ({
        value: m,
        label: `connectionForm.shopifyAuthModes.${m || 'app'}` as const,
      })),
    };
  }
  if (key === 'provider') {
    return {
      help: 'data.objectProvider',
      options: OBJECT_PROVIDERS.map((m) => ({
        value: m,
        label: `connectionForm.providers.${m || 'aws'}` as const,
      })),
    };
  }
  if (key === 'format') {
    return {
      help: 'data.objectFormat',
      options: OBJECT_FORMATS.map((m) => ({
        value: m,
        label: `connectionForm.formats.${m || 'auto'}` as const,
      })),
    };
  }
  if (key === 'allow_write') {
    return {
      help: 'data.allowWrite',
      options: OBJECT_WRITE_MODES.map((m) => ({
        value: m,
        label: `connectionForm.writeModes.${m ? 'write' : 'readOnly'}` as const,
      })),
    };
  }
  return {
    help: 'data.sslMode',
    options: SSL_MODES.map((m) => ({
      value: m,
      label: `connectionForm.sslModes.${m || 'default'}` as const,
    })),
  };
}

/** A Shopify connection that waits for (or uses) the "Authorize in Shopify" step. */
export function needsShopifyAuthorization(kind: string, config: Record<string, unknown>): boolean {
  return kind === 'shopify' && String(config.auth ?? '').toLowerCase() === 'oauth';
}

/** Read format and opt-in writing, the same for every bucket kind. */
const OBJECT_COMMON_FIELDS: ConfigField[] = [
  { key: 'format', label: 'format', type: 'select' },
  { key: 'allow_write', label: 'writeAccess', type: 'select' },
  { key: 'write_prefix', label: 'writePrefix', placeholder: 'exports/' },
];

export const KIND_SCHEMAS: Record<string, ConfigField[]> = {
  postgres: [
    { key: 'host', label: 'host', placeholder: 'localhost' },
    { key: 'port', label: 'port', placeholder: '5432', type: 'number' },
    { key: 'database', label: 'database', placeholder: 'pycaret' },
    { key: 'user', label: 'user', placeholder: 'pycaret' },
    { key: 'schema', label: 'schemaDefaultPublic', placeholder: 'public' },
    { key: 'ssl_mode', label: 'sslMode', type: 'select' },
  ],
  redshift: [
    { key: 'host', label: 'host', placeholder: 'cluster.example.redshift.amazonaws.com' },
    { key: 'port', label: 'port', placeholder: '5439', type: 'number' },
    { key: 'database', label: 'database', placeholder: 'dev' },
    { key: 'user', label: 'user', placeholder: 'awsuser' },
    { key: 'schema', label: 'schemaDefaultPublic', placeholder: 'public' },
    { key: 'ssl_mode', label: 'sslMode', type: 'select' },
  ],
  mysql: [
    { key: 'host', label: 'host', placeholder: 'localhost' },
    { key: 'port', label: 'port', placeholder: '3306', type: 'number' },
    { key: 'database', label: 'database', placeholder: 'pycaret' },
    { key: 'user', label: 'user', placeholder: 'root' },
    { key: 'ssl_mode', label: 'sslMode', type: 'select' },
  ],
  sqlserver: [
    { key: 'host', label: 'host', placeholder: 'localhost' },
    { key: 'port', label: 'port', placeholder: '1433', type: 'number' },
    { key: 'database', label: 'database', placeholder: 'pycaret' },
    { key: 'user', label: 'user', placeholder: 'sa' },
    { key: 'ssl_mode', label: 'sslMode', type: 'select' },
  ],
  oracle: [
    { key: 'host', label: 'host', placeholder: 'localhost' },
    { key: 'port', label: 'port', placeholder: '1521', type: 'number' },
    { key: 'service_name', label: 'serviceName', placeholder: 'ORCLPDB1' },
    { key: 'user', label: 'user', placeholder: 'system' },
    { key: 'schema', label: 'schemaOptional' },
  ],
  snowflake: [
    { key: 'account', label: 'account', placeholder: 'org-account' },
    { key: 'user', label: 'user' },
    { key: 'database', label: 'database' },
    { key: 'schema', label: 'schema', placeholder: 'PUBLIC' },
  ],
  bigquery: [
    { key: 'project_id', label: 'projectId', placeholder: 'my-project' },
    { key: 'dataset', label: 'dataset' },
  ],
  spark: [
    { key: 'host', label: 'host', placeholder: 'spark-connect.example.com' },
    { key: 'port', label: 'port', placeholder: '15002', type: 'number' },
    { key: 'cluster_id', label: 'clusterId', placeholder: '0123-456789-abcdefgh' },
  ],
  databricks: [
    { key: 'server_hostname', label: 'serverHostname', placeholder: 'adb-123.4.azuredatabricks.net' },
    { key: 'http_path', label: 'httpPath', placeholder: '/sql/1.0/warehouses/abc123' },
    { key: 'catalog', label: 'catalog' },
    { key: 'schema', label: 'schemaOptional' },
  ],
  s3: [
    { key: 'provider', label: 'provider', type: 'select' },
    { key: 'bucket', label: 'bucket' },
    { key: 'region', label: 'region', placeholder: 'us-east-1' },
    { key: 'account_id', label: 'accountId' },
    { key: 'endpoint_url', label: 'endpointUrl', placeholder: 'https://minio.example.com' },
    { key: 'prefix', label: 'prefix' },
    ...OBJECT_COMMON_FIELDS,
  ],
  gcs: [
    { key: 'bucket', label: 'bucket' },
    { key: 'project_id', label: 'projectId' },
    { key: 'prefix', label: 'prefix' },
    ...OBJECT_COMMON_FIELDS,
  ],
  azure_blob: [
    { key: 'account', label: 'account', placeholder: 'mystorageaccount' },
    { key: 'bucket', label: 'bucket' },
    { key: 'prefix', label: 'prefix' },
    ...OBJECT_COMMON_FIELDS,
  ],
  huggingface: [],
  wandb: [{ key: 'base_url', label: 'baseUrl', placeholder: 'https://api.wandb.ai' }],
  comet: [{ key: 'workspace', label: 'entity' }],
  shopify: [
    { key: 'shop', label: 'shop', placeholder: 'my-store.myshopify.com' },
    { key: 'auth', label: 'shopifyAuth', type: 'select' },
    { key: 'since', label: 'since', placeholder: '2026-01-01' },
  ],
  woocommerce: [
    { key: 'site_url', label: 'siteUrl', placeholder: 'https://shop.example.com' },
    { key: 'since', label: 'since', placeholder: '2026-01-01' },
  ],
  hubspot: [],
  klaviyo: [
    { key: 'since', label: 'since', placeholder: '2026-01-01' },
    { key: 'metric', label: 'klaviyoMetric', placeholder: 'Started Checkout', help: 'data.klaviyoMetric' },
  ],
  holded: [
    { key: 'since', label: 'since', placeholder: '2026-01-01' },
    { key: 'cancelled_status', label: 'holdedCancelled', placeholder: '5', help: 'data.holdedCancelled' },
  ],
  google_sheets: [
    {
      key: 'spreadsheet',
      label: 'sheetsSpreadsheet',
      placeholder: 'https://docs.google.com/spreadsheets/d/...',
      help: 'bidata.sheetsSpreadsheet',
    },
    { key: 'sheet', label: 'sheetsTab', placeholder: 'Sheet1', help: 'bidata.sheetsTab' },
    { key: 'range', label: 'sheetsRange', placeholder: 'A1:F200', help: 'bidata.sheetsRange' },
    { key: 'auth', label: 'sheetsAuth', type: 'select' },
  ],
  http: [
    { key: 'url', label: 'url', placeholder: 'https://api.example.com/items' },
    { key: 'records_path', label: 'recordsPath', placeholder: 'data.items' },
  ],
  // CSV uploads don't need a connection — they're DataSources directly.
  csv_upload: [{ key: 'path', label: 'uri', placeholder: 'file:///path/to.csv' }],
};

const KIND_LABELS: Record<string, string> = {
  postgres: 'PostgreSQL',
  mysql: 'MySQL',
  sqlserver: 'SQL Server',
  oracle: 'Oracle',
  redshift: 'Amazon Redshift',
  snowflake: 'Snowflake',
  bigquery: 'BigQuery',
  spark: 'Spark / Databricks',
  databricks: 'Databricks SQL',
  gcs: 'Google Cloud Storage',
  azure_blob: 'Azure Blob / ADLS Gen2',
  huggingface: 'Hugging Face',
  wandb: 'Weights & Biases',
  comet: 'Comet',
  shopify: 'Shopify',
  woocommerce: 'WooCommerce',
  hubspot: 'HubSpot',
  klaviyo: 'Klaviyo',
  holded: 'Holded',
  google_sheets: 'Google Sheets',
  http: 'HTTP JSON API',
  csv_upload: 'CSV file (URI)',
};

/** English kind label (product names). Prefer `useKindLabel()` in components:
 *  it translates the generic kinds (HTTP JSON API, CSV file). */
export function kindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? kind;
}

/** Kinds whose label is a description rather than a product name. */
const KIND_LABEL_KEYS = {
  http: 'connectionForm.kinds.http',
  csv_upload: 'connectionForm.kinds.csvUpload',
  excel_upload: 'connectionForm.kinds.excelUpload',
  parquet_upload: 'connectionForm.kinds.parquetUpload',
  derived: 'connectionForm.kinds.derived',
  s3: 'connectionForm.kinds.s3',
  gcs: 'connectionForm.kinds.gcs',
  azure_blob: 'connectionForm.kinds.azureBlob',
} as const;

/** Translated kind label: product names stay as they are. */
export function useKindLabel(): (kind: string) => string {
  const { t } = useTranslation('settings');
  return (kind) =>
    kind in KIND_LABEL_KEYS ? t(KIND_LABEL_KEYS[kind as keyof typeof KIND_LABEL_KEYS]) : kindLabel(kind);
}

/** Kinds that authenticate with a stored secret. */
export function kindUsesSecret(kind: string, values?: Record<string, string>): boolean {
  if (kind === 'google_sheets') return values ? sheetsAuthMode(values) !== 'link' : true;
  return kind !== 'http' && kind !== 'csv_upload';
}

/** A secret the form cannot save without: Google Sheets with an API key or a service account.
 *  (Link sharing needs none; the other kinds keep their own rules.) */
export function secretIsRequired(kind: string, values: Record<string, string>): boolean {
  return kind === 'google_sheets' && sheetsAuthMode(values) !== 'link';
}

/** The service account e-mail inside a pasted Google JSON key, so the person knows who to share
 *  the sheet with. Never returns anything else from the key. */
export function serviceAccountEmail(json: string): string | undefined {
  try {
    const email = (JSON.parse(json) as { client_email?: unknown }).client_email;
    return typeof email === 'string' && /^[^\s@]+@[^\s@]+$/.test(email) ? email : undefined;
  } catch {
    return undefined;
  }
}

/** BigQuery's secret is a service-account JSON key and is optional: without
 *  one the server falls back to its own Google credentials. */
export function secretIsOptional(kind: string): boolean {
  return kind === 'bigquery' || kind === 's3' || kind === 'gcs' || kind === 'azure_blob';
}

/** Catalogue key (ns `settings`) of the credential field label. */
export function secretLabel(kind: string, values?: Record<string, string>) {
  if (kind === 'google_sheets') {
    return sheetsAuthMode(values ?? {}) === 'service_account'
      ? ('connectionForm.secretLabels.sheetsServiceAccount' as const)
      : ('connectionForm.secretLabels.sheetsApiKey' as const);
  }
  if (kind === 'shopify') return 'connectionForm.secretLabels.shopify' as const;
  if (kind === 'woocommerce') return 'connectionForm.secretLabels.woocommerce' as const;
  if (kind === 'hubspot') return 'connectionForm.secretLabels.hubspot' as const;
  if (kind === 'klaviyo') return 'connectionForm.secretLabels.klaviyo' as const;
  if (kind === 'holded') return 'connectionForm.secretLabels.holded' as const;
  if (kind === 'spark') return 'connectionForm.secretLabels.spark' as const;
  if (kind === 'huggingface' || kind === 'wandb' || kind === 'comet')
    return 'connectionForm.secretLabels.tokenGeneric' as const;
  if (kind === 'databricks') return 'connectionForm.secretLabels.databricks' as const;
  if (kind === 's3' || kind === 'gcs' || kind === 'azure_blob')
    return 'connectionForm.secretLabels.objectStore' as const;
  return kind === 'bigquery' ? ('connectionForm.serviceAccountKey' as const) : ('connectionForm.password' as const);
}

/** Catalogue key of the "how to get the key" hint of a store or CRM connector. */
export function storeKeyHint(kind: string, values?: Record<string, string>) {
  if (kind === 'google_sheets') return `connectionForm.sheetsHints.${sheetsAuthMode(values ?? {})}` as const;
  return isStoreKind(kind) ? (`connectionForm.storeHints.${kind}` as const) : undefined;
}

/** Least-privilege advice for connectors whose sessions the server cannot
 *  force read-only (SQL queries on them rely on the login's own rights). */
const READ_ONLY_HINT_KEYS = {
  sqlserver: 'connectionForm.readOnlyHint.sqlserver',
  bigquery: 'connectionForm.readOnlyHint.bigquery',
  snowflake: 'connectionForm.readOnlyHint.snowflake',
  oracle: 'connectionForm.readOnlyHint.oracle',
  spark: 'connectionForm.readOnlyHint.spark',
} as const;

/** Catalogue key (ns `settings`) of the hint, or undefined when the kind
 *  needs none. */
export function readOnlyLoginHint(kind: string) {
  return kind in READ_ONLY_HINT_KEYS
    ? READ_ONLY_HINT_KEYS[kind as keyof typeof READ_ONLY_HINT_KEYS]
    : undefined;
}

/** Secret `kind` stored for a new credential of this connector. */
export function secretKindFor(kind: string, values?: Record<string, string>): string {
  if (kind === 'google_sheets') return sheetsAuthMode(values ?? {}) === 'service_account' ? 'opaque' : 'api_key';
  if (isStoreKind(kind)) return 'api_key';
  if (['huggingface', 'wandb', 'comet', 'databricks'].includes(kind)) return 'api_key';
  return kind === 'bigquery' || kind === 's3' || kind === 'gcs' || kind === 'azure_blob'
    ? 'opaque'
    : 'db_password';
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
/** The field that says where the data lives; a connection can't work without it. */
const REQUIRED_KEYS: Record<string, string[]> = {
  postgres: ['host', 'database'],
  redshift: ['host', 'database'],
  mysql: ['host', 'database'],
  sqlserver: ['host', 'database'],
  oracle: ['host', 'service_name'],
  snowflake: ['account', 'database'],
  bigquery: ['project_id'],
  spark: ['host'],
  databricks: ['server_hostname', 'http_path'],
  s3: ['bucket'],
  gcs: ['bucket'],
  azure_blob: ['account', 'bucket'],
  shopify: ['shop'],
  woocommerce: ['site_url'],
  google_sheets: ['spreadsheet'],
  http: ['url'],
  csv_upload: ['path'],
};

/** Labels of the required config fields that are still empty. */
export function missingRequiredFields(
  kind: string,
  values: Record<string, string>,
): ConfigFieldLabel[] {
  const required = REQUIRED_KEYS[kind] ?? [];
  return (KIND_SCHEMAS[kind] ?? [])
    .filter((f) => required.includes(f.key) && !(values[f.key] ?? '').trim())
    .map((f) => f.label);
}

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

