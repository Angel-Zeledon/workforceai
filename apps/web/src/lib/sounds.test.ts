import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  DEFAULT_SOUND_SETTINGS,
  MIN_GAP_MS,
  SOUND_CUES,
  inQuietHours,
  normalizeSoundSettings,
  playCue,
  setSoundSettings,
  soundEngine,
  synthesize,
} from './sounds';

let created = 0;
let oscillators = 0;

class FakeParam {
  value = 0;
  setValueAtTime = vi.fn();
  linearRampToValueAtTime = vi.fn();
  exponentialRampToValueAtTime = vi.fn();
}
class FakeAudioContext {
  currentTime = 0;
  state: 'running' | 'suspended' = 'running';
  destination = {};
  resume = vi.fn(() => Promise.resolve());
  constructor() {
    created += 1;
  }
  createGain() {
    return { gain: new FakeParam(), connect: vi.fn() };
  }
  createOscillator() {
    oscillators += 1;
    return { type: 'sine', frequency: new FakeParam(), connect: vi.fn(), start: vi.fn(), stop: vi.fn() };
  }
}

function gesture() {
  document.dispatchEvent(new Event('pointerdown'));
}

beforeEach(() => {
  created = 0;
  oscillators = 0;
  vi.useFakeTimers();
  vi.setSystemTime(new Date('2026-12-14T12:00:00'));
  (window as unknown as { AudioContext: unknown }).AudioContext = FakeAudioContext;
  soundEngine.reset();
  soundEngine.installUnlock();
});
afterEach(() => {
  vi.useRealTimers();
  delete (window as unknown as { AudioContext?: unknown }).AudioContext;
  Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
});

/** A gesture, then enough time for the "you just acted" guard to lapse. */
function unlock() {
  gesture();
  vi.advanceTimersByTime(2000);
}

describe('settings', () => {
  it('defaults: important cues on, click off', () => {
    expect(DEFAULT_SOUND_SETTINGS.enabled).toBe(true);
    expect(DEFAULT_SOUND_SETTINGS.cues.success).toBe(true);
    expect(DEFAULT_SOUND_SETTINGS.cues.click).toBe(false);
    expect(SOUND_CUES).toHaveLength(7);
  });
  it('normalizes partial, foreign and bad values', () => {
    const s = normalizeSoundSettings({ volume: 9, cues: { alert: false, nope: true }, quiet: { enabled: true, start: 'x' } });
    expect(s.volume).toBe(1);
    expect(s.cues.alert).toBe(false);
    expect(s.cues.success).toBe(true);
    expect(s.quiet).toEqual({ enabled: true, start: '22:00', end: '08:00' });
    expect(normalizeSoundSettings(null)).toEqual(DEFAULT_SOUND_SETTINGS);
  });
  it('quiet hours, also across midnight', () => {
    const q = { enabled: true, start: '22:00', end: '08:00' };
    expect(inQuietHours(q, new Date('2026-12-14T23:30:00'))).toBe(true);
    expect(inQuietHours(q, new Date('2026-12-14T07:59:00'))).toBe(true);
    expect(inQuietHours(q, new Date('2026-12-14T12:00:00'))).toBe(false);
    expect(inQuietHours({ ...q, enabled: false }, new Date('2026-12-14T23:30:00'))).toBe(false);
  });
});

describe('synthesis', () => {
  it('schedules one oscillator per note, for every cue', () => {
    const ctx = new FakeAudioContext() as unknown as AudioContext;
    for (const cue of SOUND_CUES) synthesize(ctx, cue, 0.5);
    expect(oscillators).toBe(2 + 2 + 3 + 2 + 2 + 2 + 1);
  });
});

describe('engine rules', () => {
  it('stays silent until the first user gesture (autoplay policy)', () => {
    vi.advanceTimersByTime(5000);
    expect(playCue('success')).toBe(false);
    expect(created).toBe(0);
    unlock();
    expect(playCue('success')).toBe(true);
    expect(created).toBe(1);
  });

  it('rate limits to one cue per 2 s and collapses a burst', () => {
    unlock();
    expect(playCue('success')).toBe(true);
    vi.advanceTimersByTime(500);
    expect(playCue('failure')).toBe(false);
    expect(playCue('alert')).toBe(false);
    vi.advanceTimersByTime(MIN_GAP_MS);
    expect(playCue('failure')).toBe(true);
    expect(oscillators).toBe(2 + 2);
  });

  it('respects the master switch and per-cue switches', () => {
    unlock();
    setSoundSettings({ ...DEFAULT_SOUND_SETTINGS, cues: { ...DEFAULT_SOUND_SETTINGS.cues, mention: false } });
    expect(playCue('mention')).toBe(false);
    expect(playCue('click')).toBe(false);
    setSoundSettings({ ...DEFAULT_SOUND_SETTINGS, enabled: false });
    expect(playCue('alert')).toBe(false);
  });

  it('is silent in quiet hours', () => {
    unlock();
    vi.setSystemTime(new Date('2026-12-14T23:00:00'));
    setSoundSettings({ ...DEFAULT_SOUND_SETTINGS, quiet: { enabled: true, start: '22:00', end: '08:00' } });
    expect(playCue('alert')).toBe(false);
  });

  it('in a hidden tab only alerts and approvals play', () => {
    unlock();
    Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
    expect(playCue('success')).toBe(false);
    expect(playCue('message')).toBe(false);
    expect(playCue('approval')).toBe(true);
    vi.advanceTimersByTime(MIN_GAP_MS);
    expect(playCue('alert')).toBe(true);
  });

  it('does not echo something the person just did, except long jobs', () => {
    unlock();
    gesture();
    expect(playCue('mention')).toBe(false);
    expect(playCue('success', { longJob: true })).toBe(true);
  });

  it('a sample ignores switches and the rate limit', () => {
    unlock();
    setSoundSettings({ ...DEFAULT_SOUND_SETTINGS, enabled: false });
    expect(playCue('click', { preview: true })).toBe(true);
    expect(playCue('click', { preview: true })).toBe(true);
  });

  it('does nothing when the browser has no Web Audio', () => {
    delete (window as unknown as { AudioContext?: unknown }).AudioContext;
    unlock();
    expect(playCue('success')).toBe(false);
  });
});
