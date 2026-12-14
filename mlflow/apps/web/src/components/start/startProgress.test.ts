import { beforeEach, describe, expect, it } from 'vitest';
import { readStartProgress, writeStartProgress } from './startProgress';

beforeEach(() => localStorage.clear());

describe('start progress', () => {
  it('is kept per user and workspace, ids only', () => {
    writeStartProgress('u1', 'w1', { question: 'sales', dataSourceId: 'ds1', map: { date: 'day' }, runId: 'r1' });
    expect(readStartProgress('u1', 'w1')).toEqual({ question: 'sales', dataSourceId: 'ds1', map: { date: 'day' }, runId: 'r1' });
    expect(readStartProgress('u2', 'w1')).toBeNull();
    expect(readStartProgress('u1', 'w2')).toBeNull();
    // Under a prefix that sign-out clears.
    expect(Object.keys(localStorage)).toEqual(['mlflow.flow.start.u1.w1']);
  });

  it('drops unknown questions, roles and odd values; null clears', () => {
    localStorage.setItem(
      'mlflow.flow.start.u1.w1',
      JSON.stringify({ question: 'sales', map: { date: 'day', bogus: 'x', amount: 3 }, done: 'yes', runId: '' }),
    );
    expect(readStartProgress('u1', 'w1')).toEqual({ question: 'sales', map: { date: 'day' } });
    localStorage.setItem('mlflow.flow.start.u1.w1', JSON.stringify({ question: 'nope' }));
    expect(readStartProgress('u1', 'w1')).toBeNull();
    localStorage.setItem('mlflow.flow.start.u1.w1', '{not json');
    expect(readStartProgress('u1', 'w1')).toBeNull();
    writeStartProgress('u1', 'w1', { question: 'leave', done: true });
    expect(readStartProgress('u1', 'w1')).toEqual({ question: 'leave', done: true });
    writeStartProgress('u1', 'w1', null);
    expect(localStorage.length).toBe(0);
  });
});
