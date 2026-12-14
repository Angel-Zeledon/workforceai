import { describe, expect, it } from 'vitest';
import { i18n } from '@/i18n';
import type { ApprovalAction } from '@/api/inbox';
import { actionBody, actionLabelKey, dyn, eventDetail, eventTitle, reasonKey, safeLink, severityTone } from './inbox.helpers';

const t = dyn(i18n.getFixedT('en', 'inbox'));
const tEs = dyn(i18n.getFixedT('es', 'inbox'));

// The webhook events the API accepts (services/api `api/webhooks.py` VALID_EVENT_TYPES) plus the ones the feed adds.
const VERBS = [
  'run.succeeded', 'run.failed', 'run.cancelled', 'deployment.created', 'deployment.deleted', 'deployment.rollback',
  'deployment.challenger_promoted', 'approval.requested', 'approval.approved', 'approval.rejected',
  'validation.requested', 'validation.decided', 'validation.override', 'deployment.decision_rule_recalibrated',
  'drift.alert', 'fairness.flag', 'llm.alert', 'genai.alert', 'retrain.decision', 'schedule.failed',
  'data_source.changed', 'data_source.refresh_failed', 'data_source.stale', 'validation.monitoring', 'data_validation.failed',
  'data_validation.warning', 'deployment.slo_breached', 'deployment.slo_recovered', 'deployment.rollout_started',
  'deployment.rollout_completed', 'deployment.rollout_rolled_back', 'monitor.alert', 'registry.version_created',
  'registry.version_imported', 'registry.stage_changed', 'registry.alias_moved', 'registry.alias_removed',
  'pipeline_run.succeeded', 'pipeline_run.failed', 'pipeline_run.cancelled', 'cost.budget.warning',
  'cost.budget.exceeded', 'comment.created', 'comment.mentioned', 'test.message',
];

describe('eventTitle', () => {
  it('translates every known verb in English and Spanish', () => {
    for (const v of VERBS) {
      expect(t(`verbs.${v}`, { defaultValue: '' }), v).not.toBe('');
      expect(tEs(`verbs.${v}`, { defaultValue: '' }), `es ${v}`).not.toBe('');
    }
    expect(eventTitle(t, { verb: 'run.failed', summary: 'x' })).toBe('Run failed');
  });

  it('falls back to the server summary, then the verb, for a verb nobody translated', () => {
    expect(eventTitle(t, { verb: 'dashboard.published', summary: 'Sales dashboard published' })).toBe('Sales dashboard published');
    expect(eventTitle(t, { verb: 'dashboard.published', summary: null })).toBe('dashboard.published');
  });

  it('adds the entity name and the summary only when they say something new', () => {
    expect(eventDetail(t, { verb: 'run.failed', summary: 'Run failed', entity_name: 'Churn' })).toBe('Churn');
    expect(eventDetail(t, { verb: 'run.failed', summary: 'boom: bad column', entity_name: 'Churn' })).toBe('boom: bad column · Churn');
    expect(eventDetail(t, { verb: 'run.failed', summary: null, entity_name: null })).toBeNull();
  });
});

describe('data source freshness events and dashboard comments', () => {
  it('names the stale and failed refresh events and links the dataset', () => {
    expect(eventTitle(t, { verb: 'data_source.stale', summary: 'x' })).toBe('Dataset is out of date');
    expect(eventTitle(tEs, { verb: 'data_source.stale', summary: 'x' })).toBe('El dataset está obsoleto');
    expect(eventTitle(t, { verb: 'data_source.refresh_failed', summary: 'x' })).toBe('Dataset refresh failed');
    expect(
      eventDetail(t, { verb: 'data_source.stale', summary: 'Sales has not been refreshed for 30 hours (limit 24).', entity_name: 'Sales' }),
    ).toBe('Sales has not been refreshed for 30 hours (limit 24).');
    expect(safeLink('/workspaces/w1/datasets/ds1')).toBe('/workspaces/w1/datasets/ds1');
  });

  it('labels a dashboard as the thing commented on, in both languages', () => {
    expect(t('kinds.dashboard')).toBe('Dashboard');
    expect(tEs('kinds.dashboard')).toBe('Panel de control');
    expect(t('verbs.comment.created')).toBe('New comment');
    expect(safeLink('/workspaces/w1/dashboards/d1')).toBe('/workspaces/w1/dashboards/d1');
  });
});

describe('approval actions', () => {
  const approve: ApprovalAction = { action: 'approve', method: 'POST', path: '/model-approvals/a/approve', body: {}, needs_reason: false };

  it('puts the reason under the key each decision route reads', () => {
    expect(reasonKey('/model-approvals/a/reject')).toBe('reason');
    expect(reasonKey('/validations/v/decision')).toBe('rationale');
    expect(reasonKey('/approvals/w/reject')).toBe('comment');
    expect(actionBody({ ...approve, path: '/validations/v/decision', body: { decision: 'reject' } }, '  too risky ')).toEqual({
      decision: 'reject',
      rationale: 'too risky',
    });
    expect(actionBody(approve)).toEqual({});
    expect(actionBody(approve, '   ')).toEqual({});
  });

  it('says accept and decline for an ownership transfer', () => {
    expect(actionLabelKey('ownership_transfer', 'approve')).toBe('approvals.accept');
    expect(actionLabelKey('ownership_transfer', 'reject')).toBe('approvals.decline');
    expect(actionLabelKey('model_go_live', 'reject')).toBe('approvals.reject');
  });
});

describe('safeLink and tones', () => {
  it('only follows paths inside the app', () => {
    expect(safeLink('/runs/r1')).toBe('/runs/r1');
    expect(safeLink('https://evil.example')).toBeNull();
    expect(safeLink('//evil.example')).toBeNull();
    expect(safeLink('javascript:alert(1)')).toBeNull();
    expect(safeLink(null)).toBeNull();
  });

  it('maps severity to a tone', () => {
    expect(severityTone('error')).toBe('danger');
    expect(severityTone('warning')).toBe('warn');
    expect(severityTone('info')).toBe('neutral');
  });
});
