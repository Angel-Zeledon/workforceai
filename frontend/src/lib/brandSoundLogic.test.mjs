// Brand sounds: pure rules (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DEFAULT_SOUND_SETTINGS, SOUNDS, SOUND_IDS, createLimiter, mayPlay, mergeSoundSettings, peakGain, soundForEvent, soundLength, takeWelcome,
} from "./brandSoundLogic.ts";

test("every sound is short, soft and made of the motif", () => {
  for (const id of SOUND_IDS) {
    assert.ok(SOUNDS[id].peak <= 0.12, `${id} peak`);
    assert.ok(peakGain(id, 1) <= 0.12);
    const len = soundLength(id);
    assert.ok(len >= 150 && len <= 600, `${id} length ${len}`);
  }
  assert.equal(peakGain("welcome", 0), 0);
});

test("defaults: welcome, success and attention on; sent off; low volume", () => {
  const d = DEFAULT_SOUND_SETTINGS;
  assert.deepEqual(d.perSound, { welcome: true, success: true, attention: true, sent: false });
  assert.ok(d.volume > 0 && d.volume <= 0.7);
  assert.equal(d.attentionInBackground, false);
});

test("merging keeps valid values and falls back on broken ones", () => {
  assert.deepEqual(mergeSoundSettings(null), DEFAULT_SOUND_SETTINGS);
  assert.deepEqual(mergeSoundSettings("x"), DEFAULT_SOUND_SETTINGS);
  const m = mergeSoundSettings({ volume: 5, enabled: false, perSound: { sent: true, success: "no" }, extra: 1 });
  assert.equal(m.volume, 1);
  assert.equal(m.enabled, false);
  assert.equal(m.perSound.sent, true);
  assert.equal(m.perSound.success, true);
  assert.equal(mergeSoundSettings({ volume: NaN }).volume, DEFAULT_SOUND_SETTINGS.volume);
  assert.equal(mergeSoundSettings({ volume: -3 }).volume, 0);
});

test("the rate limiter lets one sound through per window and groups the burst", () => {
  const l = createLimiter(2000);
  assert.equal(l.allow(10_000), true);
  assert.equal(l.allow(10_500), false);
  assert.equal(l.allow(11_999), false);
  assert.equal(l.allow(12_000), true);
  l.reset();
  assert.equal(l.allow(12_001), true);
});

test("events map to sounds; the needs-you count only sounds when it goes up", () => {
  assert.equal(soundForEvent({ kind: "login" }), "welcome");
  assert.equal(soundForEvent({ kind: "request.done" }), "success");
  assert.equal(soundForEvent({ kind: "approval.granted" }), "success");
  assert.equal(soundForEvent({ kind: "needsYou", from: 1, to: 2 }), "attention");
  assert.equal(soundForEvent({ kind: "needsYou", from: 2, to: 2 }), null);
  assert.equal(soundForEvent({ kind: "needsYou", from: 3, to: 1 }), null);
  assert.equal(soundForEvent({ kind: "message.sent" }), "sent");
  assert.equal(soundForEvent({ kind: "other" }), null);
});

test("who may play: master, per-sound toggle, volume, background tabs, company switch", () => {
  const s = DEFAULT_SOUND_SETTINGS;
  assert.equal(mayPlay("success", { settings: s, tabVisible: true }), true);
  assert.equal(mayPlay("sent", { settings: s, tabVisible: true }), false);
  assert.equal(mayPlay("success", { settings: { ...s, enabled: false }, tabVisible: true }), false);
  assert.equal(mayPlay("success", { settings: { ...s, volume: 0 }, tabVisible: true }), false);
  assert.equal(mayPlay("success", { settings: s, tabVisible: false }), false);
  assert.equal(mayPlay("attention", { settings: s, tabVisible: false }), false);
  assert.equal(mayPlay("attention", { settings: { ...s, attentionInBackground: true }, tabVisible: false }), true);
  assert.equal(mayPlay("welcome", { settings: s, tabVisible: true, orgDisabled: true }), false);
});

test("welcome plays once per session, and still plays if storage is blocked", () => {
  const mem = new Map();
  const store = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) };
  assert.equal(takeWelcome(store), true);
  assert.equal(takeWelcome(store), false);
  assert.equal(takeWelcome(null), true);
  assert.equal(takeWelcome({ getItem() { throw new Error("blocked"); }, setItem() {} }), true);
});
