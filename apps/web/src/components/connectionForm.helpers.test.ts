import { describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import {
  buildConnectionConfig,
  kindLabel,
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
        expect(i18n.t(`connectionForm.fields.${k}`, { ns: 'settings', lng })).not.toContain('connectionForm');
      }
    }
  });
});
