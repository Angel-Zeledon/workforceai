import assert from 'node:assert/strict';
import { test } from 'node:test';

import { AUTO_KEY, LAST_KEY, decide, isApp, readChoice, saveAuto, saveLast, wantsChooser } from '../lib/choice.mjs';

const memory = (init = {}) => {
  const m = new Map(Object.entries(init));
  return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => void m.set(k, String(v)), removeItem: (k) => void m.delete(k), m };
};

test('isApp accepts only the two apps', () => {
  assert.equal(isApp('office'), true);
  assert.equal(isApp('labs'), true);
  for (const v of ['', 'app', 'Office', null, undefined, 1]) assert.equal(isApp(v), false);
});

test('redirects only with a valid last app and the auto flag', () => {
  assert.deepEqual(decide({ search: '', last: 'labs', auto: true }), { action: 'redirect', app: 'labs' });
  assert.deepEqual(decide({ search: '', last: 'labs', auto: false }), { action: 'show', last: 'labs' });
  assert.deepEqual(decide({ search: '', last: null, auto: true }), { action: 'show', last: null });
  assert.deepEqual(decide({ search: '', last: 'evil', auto: true }), { action: 'show', last: null });
});

test('?choose=1 turns the redirect off', () => {
  assert.deepEqual(decide({ search: '?choose=1', last: 'office', auto: true }), { action: 'show', last: 'office' });
  assert.deepEqual(decide({ search: '?x=2&choose=1', last: 'office', auto: true }), { action: 'show', last: 'office' });
  assert.equal(wantsChooser('?choose=0'), false);
  assert.equal(wantsChooser(''), false);
  assert.equal(wantsChooser(undefined), false);
});

test('saves and reads the choice, ignoring junk', () => {
  const s = memory();
  saveLast(s, 'office');
  saveAuto(s, true);
  assert.deepEqual(readChoice(s), { last: 'office', auto: true });
  saveLast(s, 'bogus');
  assert.equal(s.m.get(LAST_KEY), 'office');
  saveAuto(s, false);
  assert.equal(s.m.has(AUTO_KEY), false);
  assert.deepEqual(readChoice(memory({ [LAST_KEY]: 'hacked' })), { last: null, auto: false });
});

test('blocked storage never throws', () => {
  const boom = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); }, removeItem() { throw new Error('denied'); } };
  assert.deepEqual(readChoice(boom), { last: null, auto: false });
  assert.doesNotThrow(() => { saveLast(boom, 'labs'); saveAuto(boom, true); saveAuto(boom, false); });
});

test('no saved choice: nothing to redirect to and no "enter last" block', () => {
  assert.deepEqual(decide({ search: '', last: null, auto: false }), { action: 'show', last: null });
  assert.deepEqual(decide({ search: '', last: null, auto: true }), { action: 'show', last: null });
});
