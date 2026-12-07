import { describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import {
  buildConnectionConfig,
  kindLabel,
  missingRequiredFields,
  readOnlyLoginHint,
  secretKindFor,
  secretLabel,
  storeKeyHint,
} from './connectionForm.helpers';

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
    expect(i18n.t(key!, { ns: 'settings' })).toMatch(/custom app/);
    expect(storeKeyHint('postgres')).toBeUndefined();
    await i18n.changeLanguage('es');
    expect(i18n.t(key!, { ns: 'settings' })).toMatch(/app personalizada/);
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
