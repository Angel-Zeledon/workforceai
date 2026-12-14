import { describe, expect, it } from 'vitest';
import {
  buildCondition,
  buildInput,
  deliveryTone,
  destinationValid,
  draftFromRule,
  emptyDraft,
  kindFields,
  stepIssue,
} from './actions.helpers';

describe('actions helpers', () => {
  it('builds the condition of a prediction rule with a number for numeric comparisons', () => {
    const d = { ...emptyDraft(), column: ' probability_churn ', op: '>=', value: '0.7', minRows: '20' };
    expect(buildCondition(d)).toEqual({ min_rows: 20, column: 'probability_churn', op: '>=', value: 0.7 });
    expect(buildCondition({ ...d, op: '==', value: 'churn' })).toMatchObject({ op: '==', value: 'churn' });
    expect(buildCondition({ ...d, op: 'is_empty', value: '' })).toEqual({
      min_rows: 20,
      column: 'probability_churn',
      op: 'is_empty',
    });
    expect(buildCondition({ ...emptyDraft(), scheduleId: 's1' })).toEqual({ min_rows: 1, schedule_id: 's1' });
  });

  it('builds the other triggers', () => {
    expect(buildCondition({ ...emptyDraft(), trigger: 'drift.alert', minPsi: '0.3' })).toEqual({ min_psi: 0.3 });
    expect(buildCondition({ ...emptyDraft(), trigger: 'drift.alert' })).toEqual({});
    expect(buildCondition({ ...emptyDraft(), trigger: 'retrain.finished', outcomes: ['kept'] })).toEqual({
      outcomes: ['kept'],
    });
    expect(buildCondition({ ...emptyDraft(), trigger: 'deployment.error', column: 'x' })).toEqual({});
  });

  it('builds the request and reads a rule back', () => {
    const d = { ...emptyDraft(), name: ' Churn ', destinationId: 'd1', template: ' hi ', sampleRows: '3', cooldown: '15' };
    expect(buildInput(d)).toMatchObject({
      name: 'Churn',
      destination_id: 'd1',
      template: 'hi',
      sample_rows: 3,
      cooldown_minutes: 15,
    });
    const back = draftFromRule({
      id: 'r',
      workspace_id: 'w',
      deployment_id: 'x',
      deployment_slug: null,
      name: 'Churn',
      trigger: 'prediction.completed',
      condition: { column: 'p', op: '>', value: 0.5, min_rows: 4, schedule_id: 's' },
      condition_text: 'p > 0.5',
      destination: { id: 'd1', name: 'Slack', kind: 'slack', enabled: true },
      template: null,
      sample_rows: 2,
      cooldown_minutes: 0,
      enabled: true,
      last_fired_at: null,
      last_status: null,
      created_at: null,
    });
    expect(back).toMatchObject({ column: 'p', value: '0.5', minRows: '4', scheduleId: 's', destinationId: 'd1' });
  });

  it('says what blocks each step', () => {
    const d = emptyDraft();
    expect(stepIssue('trigger', d)).toBeNull();
    expect(stepIssue('condition', d)).toBeNull();
    expect(stepIssue('condition', { ...d, minRows: '0' })).toBe('minRows');
    expect(stepIssue('condition', { ...d, column: 'p', value: '' })).toBe('value');
    expect(stepIssue('condition', { ...d, column: 'p', value: 'abc' })).toBe('number');
    expect(stepIssue('condition', { ...d, column: 'p', op: '==', value: 'abc' })).toBeNull();
    expect(stepIssue('condition', { ...d, trigger: 'drift.alert', minPsi: '-1' })).toBe('psi');
    expect(stepIssue('destination', d)).toBe('destination');
    expect(stepIssue('destination', { ...d, destinationId: 'x' })).toBeNull();
    expect(stepIssue('message', d)).toBe('name');
    const ok = { ...d, name: 'n' };
    expect(stepIssue('message', { ...ok, template: '{{password}}' })).toBe('field');
    expect(stepIssue('message', { ...ok, template: '{{ rule }} {{count}}' })).toBeNull();
    expect(stepIssue('message', { ...ok, template: 'x'.repeat(501) })).toBe('template');
    expect(stepIssue('message', { ...ok, sampleRows: '11' })).toBe('sample');
    expect(stepIssue('message', { ...ok, cooldown: '-1' })).toBe('cooldown');
  });

  it('knows the fields of each destination', () => {
    expect(kindFields('telegram')).toEqual(['bot_token', 'chat_id']);
    expect(kindFields('email')).toEqual(['user_ids']);
    expect(kindFields('webhook')).toEqual(['url', 'secret']);
    expect(kindFields('slack')).toEqual(['url']);
    expect(kindFields('teams')).toEqual(['url']);
    expect(kindFields('pagerduty')).toEqual(['routing_key']);
    expect(destinationValid('pagerduty', 'a', { routing_key: 'a'.repeat(32) })).toBe(true);
    expect(destinationValid('pagerduty', 'a', { routing_key: 'short' })).toBe(false);
    expect(destinationValid('slack', 'a', { url: 'https://hooks.slack.com/x' })).toBe(true);
    expect(destinationValid('slack', '', { url: 'https://x' })).toBe(false);
    expect(destinationValid('telegram', 'a', { bot_token: 't' })).toBe(false);
    expect(destinationValid('email', 'a', { user_ids: ['u'] })).toBe(true);
    expect(deliveryTone('sent')).toBe('success');
    expect(deliveryTone('failed')).toBe('danger');
    expect(deliveryTone('skipped')).toBe('warn');
  });
});
