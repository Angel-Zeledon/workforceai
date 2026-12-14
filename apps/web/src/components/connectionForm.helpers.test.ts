import { describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import {
  buildConnectionConfig,
  kindLabel,
  kindUsesSecret,
  secretIsRequired,
  serviceAccountEmail,
  sheetsAuthMode,
  KIND_SCHEMAS,
  missingRequiredFields,
  needsShopifyAuthorization,
  readOnlyLoginHint,
  secretKindFor,
  secretLabel,
  selectChoices,
  storeKeyHint,
} from './connectionForm.helpers';
import { isTestWarning } from './connectionTestError';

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

describe('store and CRM connectors', () => {
  it('names the products and asks for the right key', () => {
    expect(kindLabel('shopify')).toBe('Shopify');
    expect(kindLabel('woocommerce')).toBe('WooCommerce');
    expect(kindLabel('hubspot')).toBe('HubSpot');
    expect(i18n.t(secretLabel('woocommerce'), { ns: 'settings' })).toMatch(/consumer key/);
    expect(i18n.t(secretLabel('hubspot'), { ns: 'settings' })).toMatch(/Private app token/);
    expect(secretKindFor('shopify')).toBe('api_key');
    expect(secretKindFor('postgres')).toBe('db_password');
  });

  it('explains how to get the key, in both languages', async () => {
    const key = storeKeyHint('shopify');
    expect(key).toBeDefined();
    expect(i18n.t(key!, { ns: 'settings' })).toMatch(/Dev Dashboard/);
    expect(i18n.t(key!, { ns: 'settings' })).not.toMatch(/custom app in your Shopify admin/);
    expect(storeKeyHint('postgres')).toBeUndefined();
    await i18n.changeLanguage('es');
    expect(i18n.t(key!, { ns: 'settings' })).toMatch(/Dev Dashboard/);
    expect(i18n.t('connections.testError.shopify_orders_limited_60d', { ns: 'settings' })).toMatch(
      /60 días/,
    );
    await i18n.changeLanguage('en');
  });

  it('needs the shop address and builds the config', () => {
    expect(missingRequiredFields('shopify', {})).toEqual(['shop']);
    expect(missingRequiredFields('woocommerce', { site_url: 'https://a.com' })).toEqual([]);
    expect(missingRequiredFields('hubspot', {})).toEqual([]);
    expect(buildConnectionConfig('shopify', { shop: 'my-store', since: '' })).toEqual({
      shop: 'my-store',
    });
  });
});

describe('Shopify sign-in modes', () => {
  it('lets the user pick whose store it is, own store by default', () => {
    const choices = selectChoices('auth');
    expect(choices.help).toBe('data.shopifyAuth');
    expect(choices.options.map((o) => o.value)).toEqual(['', 'oauth']);
    for (const o of choices.options) {
      expect(i18n.t(o.label, { ns: 'settings' })).not.toBe(o.label);
    }
    expect(selectChoices('ssl_mode').options.map((o) => o.value)).toEqual(['', 'require', 'verify']);
    expect(buildConnectionConfig('shopify', { shop: 's', auth: '' })).toEqual({ shop: 's' });
    expect(buildConnectionConfig('shopify', { shop: 's', auth: 'oauth' })).toEqual({
      shop: 's',
      auth: 'oauth',
    });
  });

  it('only a client store needs the authorization step', () => {
    expect(needsShopifyAuthorization('shopify', { auth: 'oauth' })).toBe(true);
    expect(needsShopifyAuthorization('shopify', {})).toBe(false);
    expect(needsShopifyAuthorization('woocommerce', { auth: 'oauth' })).toBe(false);
  });

  it('treats the 60-day window as a warning, not a failure', () => {
    expect(isTestWarning('shopify_orders_limited_60d')).toBe(true);
    expect(isTestWarning('auth_failed')).toBe(false);
    expect(isTestWarning(null)).toBe(false);
  });
});


describe('Klaviyo and Holded', () => {
  it('are store connectors with their own key and hint', () => {
    expect(kindLabel('klaviyo')).toBe('Klaviyo');
    expect(kindLabel('holded')).toBe('Holded');
    expect(secretKindFor('klaviyo')).toBe('api_key');
    expect(i18n.t(secretLabel('klaviyo'), { ns: 'settings' })).toMatch(/pk_/);
    expect(i18n.t(storeKeyHint('holded')!, { ns: 'settings' })).toMatch(/never writes/);
    expect(i18n.t(storeKeyHint('klaviyo')!, { ns: 'settings', lng: 'es' })).toMatch(/Claves de API/);
    expect(missingRequiredFields('klaviyo', {})).toEqual([]);
    expect(buildConnectionConfig('klaviyo', { metric: 'Started Checkout' })).toEqual({ metric: 'Started Checkout' });
    expect(buildConnectionConfig('holded', { cancelled_status: '5, 6' })).toEqual({ cancelled_status: '5, 6' });
    expect(i18n.t(storeKeyHint('holded')!, { ns: 'settings' })).toMatch(/Beta: tested against Holded/);
    expect(buildConnectionConfig('holded', { since: '2026-01-01' })).toEqual({ since: '2026-01-01' });
  });
});

describe('Spark / Databricks connector', () => {
  it('asks for the host, optionally a port and cluster, and builds a typed config', () => {
    expect(kindLabel('spark')).toBe('Spark / Databricks');
    expect(missingRequiredFields('spark', { host: '' })).toEqual(['host']);
    expect(missingRequiredFields('spark', { host: 'spark.example.com' })).toEqual([]);
    expect(
      buildConnectionConfig('spark', { host: 'spark.example.com', port: '15002', cluster_id: 'abc-123' }),
    ).toEqual({ host: 'spark.example.com', port: 15002, cluster_id: 'abc-123' });
  });

  it('labels the token and says the server cannot force a read-only session', () => {
    expect(i18n.t(secretLabel('spark'), { ns: 'settings' })).toMatch(/token/i);
    expect(hint('spark')).toMatch(/only read/);
    expect(secretKindFor('spark')).toBe('db_password');
  });
});

describe('object storage fields', () => {
  it('offers provider, format and write choices and keeps defaults out of the config', () => {
    expect(selectChoices('provider').options.map((o) => o.value)).toEqual(['', 'minio', 'r2', 'wasabi', 'other']);
    expect(selectChoices('format').options.map((o) => o.value)).toContain('delta');
    expect(selectChoices('allow_write').options.map((o) => o.value)).toEqual(['', 'true']);
    expect(
      buildConnectionConfig('s3', { bucket: 'b', provider: '', format: '', allow_write: '' }),
    ).toEqual({ bucket: 'b' });
    expect(
      buildConnectionConfig('gcs', { bucket: 'b', allow_write: 'true', write_prefix: 'exports/', format: 'parquet' }),
    ).toEqual({ bucket: 'b', allow_write: 'true', write_prefix: 'exports/', format: 'parquet' });
  });

  it('has every label translated in en and es', () => {
    for (const lng of ['en', 'es']) {
      for (const k of ['provider', 'accountId', 'format', 'writeAccess', 'writePrefix']) {
        expect(i18n.t(`connectionForm.fields.${k}` as 'connectionForm.fields.provider', { ns: 'settings', lng })).not.toContain('connectionForm');
      }
    }
  });
});

describe('Google Sheets', () => {
  const tr = (key: string, lng = 'en') => (i18n.t as unknown as (k: string, o: Record<string, unknown>) => string)(key, { ns: 'settings', lng });

  it('has its own fields and label', () => {
    expect(kindLabel('google_sheets')).toBe('Google Sheets');
    expect(KIND_SCHEMAS.google_sheets.map((f) => f.key)).toEqual(['spreadsheet', 'sheet', 'range', 'auth']);
    for (const f of KIND_SCHEMAS.google_sheets) {
      expect(tr(`connectionForm.fields.${f.label}`), f.key).not.toMatch(/^connectionForm/);
      expect(tr(`connectionForm.fields.${f.label}`, 'es'), `es ${f.key}`).not.toMatch(/^connectionForm/);
    }
  });

  it('needs the spreadsheet and nothing else', () => {
    expect(missingRequiredFields('google_sheets', {})).toEqual(['sheetsSpreadsheet']);
    expect(missingRequiredFields('google_sheets', { spreadsheet: 'https://docs.google.com/spreadsheets/d/abc' })).toEqual([]);
    expect(
      buildConnectionConfig('google_sheets', { spreadsheet: 'x', sheet: 'Sales', range: 'A1:F200', auth: 'api_key' }),
    ).toEqual({ spreadsheet: 'x', sheet: 'Sales', range: 'A1:F200', auth: 'api_key' });
    expect(buildConnectionConfig('google_sheets', { spreadsheet: 'x', auth: '' })).toEqual({ spreadsheet: 'x' });
  });

  it('asks for a key only when the sheet is not shared by link', () => {
    expect(sheetsAuthMode({})).toBe('link');
    expect(sheetsAuthMode({ auth: 'service_account' })).toBe('service_account');
    expect(kindUsesSecret('google_sheets', {})).toBe(false);
    expect(kindUsesSecret('google_sheets', { auth: 'api_key' })).toBe(true);
    expect(secretIsRequired('google_sheets', {})).toBe(false);
    expect(secretIsRequired('google_sheets', { auth: 'api_key' })).toBe(true);
    expect(secretIsRequired('google_sheets', { auth: 'service_account' })).toBe(true);
    expect(secretIsRequired('bigquery', {})).toBe(false);
    // The other kinds keep their rules.
    expect(kindUsesSecret('postgres')).toBe(true);
    expect(kindUsesSecret('http')).toBe(false);
  });

  it('stores the right kind of secret and labels it per mode', () => {
    expect(secretKindFor('google_sheets', { auth: 'api_key' })).toBe('api_key');
    expect(secretKindFor('google_sheets', { auth: 'service_account' })).toBe('opaque');
    expect(tr(secretLabel('google_sheets', { auth: 'api_key' }))).toMatch(/API key/);
    expect(tr(secretLabel('google_sheets', { auth: 'service_account' }))).toMatch(/JSON key/);
  });

  it('has a how-to hint per mode in English and Spanish, and mode choices', () => {
    for (const mode of ['link', 'api_key', 'service_account'] as const) {
      const key = storeKeyHint('google_sheets', mode === 'link' ? {} : { auth: mode })!;
      expect(key).toBe(`connectionForm.sheetsHints.${mode}`);
      expect(tr(key).length).toBeGreaterThan(40);
      expect(tr(key, 'es').length).toBeGreaterThan(40);
    }
    expect(tr(storeKeyHint('google_sheets', { auth: 'service_account' })!)).toMatch(/e-mail as Viewer/);
    const choices = selectChoices('auth', 'google_sheets');
    expect(choices.help).toBe('bidata.sheetsAuth');
    expect(choices.options.map((o) => o.value)).toEqual(['', 'api_key', 'service_account']);
    for (const o of choices.options) expect(tr(o.label, 'es')).not.toMatch(/^connectionForm/);
    // Shopify keeps its own auth choices.
    expect(selectChoices('auth', 'shopify').help).toBe('data.shopifyAuth');
    expect(selectChoices('auth').help).toBe('data.shopifyAuth');
  });

  it('reads only the e-mail out of a pasted service account key', () => {
    const key = JSON.stringify({ client_email: 'bot@proj.iam.gserviceaccount.com', private_key: 'secret' });
    expect(serviceAccountEmail(key)).toBe('bot@proj.iam.gserviceaccount.com');
    expect(serviceAccountEmail('not json')).toBeUndefined();
    expect(serviceAccountEmail('{"client_email": "nope"}')).toBeUndefined();
    expect(serviceAccountEmail('{}')).toBeUndefined();
  });
});
