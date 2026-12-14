import { describe, expect, it } from 'vitest';
import { en } from '@/i18n/resources';
import es from '@/i18n/locales/es/help/data.json';
import esSettings from '@/i18n/locales/es/settings.json';

describe('Spark connection copy', () => {
  it('has a short help entry and Spanish strings for every new field', () => {
    const help = en.help.data.sparkConnect;
    expect(help.body.length).toBeLessThanOrEqual(320);
    expect(es.sparkConnect.body.length).toBeLessThanOrEqual(320);
    expect(Object.keys(esSettings.connectionForm.fields)).toContain('clusterId');
    expect(esSettings.connectionForm.secretLabels).toHaveProperty('spark');
    expect(esSettings.connectionForm.readOnlyHint).toHaveProperty('spark');
    expect(esSettings.connectionForm).toHaveProperty('sparkLead');
  });
});
