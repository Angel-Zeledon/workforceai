import { describe, expect, it } from 'vitest';
import { refreshErrorSentence } from './featstoreUi';

describe('refreshErrorSentence', () => {
  it('fills the stored values into the sentence', () => {
    const text = refreshErrorSentence('online_feature_rows_limit_reached', { rows: 40, used: 0, cap: 30 });
    expect(text).toContain('Publishing 40 rows');
    expect(text).toContain('30 online feature rows');
    expect(text).not.toMatch(/\{\{/);
  });

  it('never returns a sentence with a bare placeholder', () => {
    expect(refreshErrorSentence('online_feature_rows_limit_reached', null)).toBeNull();
    expect(refreshErrorSentence('online_feature_rows_limit_reached', { rows: 40 })).toBeNull();
  });

  it('gives sentences without values and nothing for unknown codes', () => {
    expect(refreshErrorSentence('featstore_materialize_failed', null)).toMatch(/could not be refreshed/);
    expect(refreshErrorSentence('no_such_code', {})).toBeNull();
    expect(refreshErrorSentence(null, null)).toBeNull();
  });
});
