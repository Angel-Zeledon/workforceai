/**
 * Notification sounds, synthesized with the Web Audio API (no audio files).
 *
 * Every cue is a few short sine/triangle notes with a soft envelope. The
 * engine decides whether a cue may play at all: master switch, per-cue
 * switch, quiet hours, hidden tab (only alerts and approvals break through),
 * browser autoplay rules (needs one user gesture first) and a rate limit of
 * one cue per `MIN_GAP_MS` (a burst collapses into its first cue). Sounds
 * are never the only signal: callers keep their visual badge or toast.
 */

export const SOUND_CUES = ['success', 'failure', 'alert', 'approval', 'mention', 'message', 'click'] as const;
export type SoundCue = (typeof SOUND_CUES)[number];

export interface QuietHours {
  enabled: boolean;
  /** "HH:MM" local time. A range that crosses midnight (22:00 to 08:00) is fine. */
  start: string;
  end: string;
}

export interface SoundSettings {
  /** Master switch. */
  enabled: boolean;
  /** 0..1 */
  volume: number;
  cues: Record<SoundCue, boolean>;
  quiet: QuietHours;
}

/** Important cues on, the click sound off. */
export const DEFAULT_SOUND_SETTINGS: SoundSettings = {
  enabled: true,
  volume: 0.6,
  cues: { success: true, failure: true, alert: true, approval: true, mention: true, message: true, click: false },
  quiet: { enabled: false, start: '22:00', end: '08:00' },
};

/** Cues that may play while the tab is hidden: the ones that need a person. */
export const HIDDEN_TAB_CUES: readonly SoundCue[] = ['alert', 'approval'];
/** At most one cue per this many ms. */
export const MIN_GAP_MS = 2000;

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;

/** Merge a stored (possibly partial or foreign) value over the defaults. */
export function normalizeSoundSettings(raw: unknown): SoundSettings {
  const d = DEFAULT_SOUND_SETTINGS;
  const r = (raw && typeof raw === 'object' ? raw : {}) as Partial<Record<keyof SoundSettings, unknown>>;
  const cuesRaw = (r.cues && typeof r.cues === 'object' ? r.cues : {}) as Record<string, unknown>;
  const cues = { ...d.cues };
  for (const c of SOUND_CUES) if (typeof cuesRaw[c] === 'boolean') cues[c] = cuesRaw[c] as boolean;
  const q = (r.quiet && typeof r.quiet === 'object' ? r.quiet : {}) as Record<string, unknown>;
  const vol = typeof r.volume === 'number' && Number.isFinite(r.volume) ? Math.min(1, Math.max(0, r.volume)) : d.volume;
  return {
    enabled: typeof r.enabled === 'boolean' ? r.enabled : d.enabled,
    volume: vol,
    cues,
    quiet: {
      enabled: typeof q.enabled === 'boolean' ? q.enabled : d.quiet.enabled,
      start: typeof q.start === 'string' && HHMM.test(q.start) ? q.start : d.quiet.start,
      end: typeof q.end === 'string' && HHMM.test(q.end) ? q.end : d.quiet.end,
    },
  };
}

function minutes(hhmm: string): number {
  const [h, m] = hhmm.split(':').map(Number);
  return h * 60 + m;
}

/** True when `now` falls inside the quiet range (inclusive start, exclusive end). */
export function inQuietHours(q: QuietHours, now: Date): boolean {
  if (!q.enabled) return false;
  const a = minutes(q.start);
  const b = minutes(q.end);
  if (a === b) return false;
  const n = now.getHours() * 60 + now.getMinutes();
  return a < b ? n >= a && n < b : n >= a || n < b;
}

/** A note: frequency (Hz), start offset (s), length (s), peak gain (0..1 of the master volume). */
type Note = readonly [freq: number, at: number, len: number, gain: number];
interface CueSpec {
  wave: OscillatorType;
  notes: readonly Note[];
}

/** The sound design: short and soft, each cue with its own contour. */
export const CUE_SPECS: Record<SoundCue, CueSpec> = {
  // rising major third
  success: { wave: 'sine', notes: [[523.25, 0, 0.14, 0.5], [659.25, 0.11, 0.22, 0.5]] },
  // falling minor second, lower
  failure: { wave: 'triangle', notes: [[311.13, 0, 0.16, 0.5], [233.08, 0.14, 0.3, 0.5]] },
  // two quick identical pulses
  alert: { wave: 'triangle', notes: [[880, 0, 0.1, 0.55], [880, 0.16, 0.1, 0.55], [1046.5, 0.32, 0.16, 0.55]] },
  // calm "ask": up a fourth, held
  approval: { wave: 'sine', notes: [[392, 0, 0.14, 0.5], [523.25, 0.13, 0.32, 0.5]] },
  // bright single ping with a short tail
  mention: { wave: 'sine', notes: [[1174.66, 0, 0.18, 0.45], [1567.98, 0.06, 0.2, 0.25]] },
  // soft low blip
  message: { wave: 'sine', notes: [[659.25, 0, 0.09, 0.35], [783.99, 0.08, 0.12, 0.3]] },
  // tiny tick
  click: { wave: 'sine', notes: [[1400, 0, 0.04, 0.3]] },
};

type AudioCtor = typeof AudioContext;

function audioCtor(): AudioCtor | undefined {
  if (typeof window === 'undefined') return undefined;
  const w = window as unknown as { AudioContext?: AudioCtor; webkitAudioContext?: AudioCtor };
  return w.AudioContext ?? w.webkitAudioContext;
}

/** Schedule the notes of `cue` on `ctx` (exported for tests). */
export function synthesize(ctx: AudioContext, cue: SoundCue, volume: number): void {
  const spec = CUE_SPECS[cue];
  const t0 = ctx.currentTime + 0.01;
  const master = ctx.createGain();
  master.gain.value = Math.min(1, Math.max(0, volume)) * 0.35; // keep subtle even at 100%
  master.connect(ctx.destination);
  for (const [freq, at, len, gain] of spec.notes) {
    const osc = ctx.createOscillator();
    const env = ctx.createGain();
    osc.type = spec.wave;
    osc.frequency.value = freq;
    const start = t0 + at;
    env.gain.setValueAtTime(0.0001, start);
    env.gain.linearRampToValueAtTime(gain, start + 0.012);
    env.gain.exponentialRampToValueAtTime(0.0001, start + len);
    osc.connect(env);
    env.connect(master);
    osc.start(start);
    osc.stop(start + len + 0.02);
  }
}

export interface PlayOptions {
  /** "Play sample": ignores switches, quiet hours, hidden tab and the rate limit. */
  preview?: boolean;
  /** Completion of a long job: plays even right after something the person did. */
  longJob?: boolean;
}

class SoundEngine {
  private ctx: AudioContext | null = null;
  private unlocked = false;
  private listening = false;
  private lastAt = -Infinity;
  settings: SoundSettings = DEFAULT_SOUND_SETTINGS;
  /** Time of the person's last own action (a click or key), for the self-feedback guard. */
  private lastGestureAt = -Infinity;

  /** Resume audio on the first user gesture (autoplay policy). Safe to call many times. */
  installUnlock(): void {
    if (this.listening || typeof document === 'undefined') return;
    this.listening = true;
    const on = () => {
      this.lastGestureAt = Date.now();
      if (this.unlocked) return;
      this.unlocked = true;
      const Ctor = audioCtor();
      if (!Ctor) return;
      try {
        this.ctx ??= new Ctor();
        void this.ctx.resume?.();
      } catch {
        /* no audio device: stay silent */
      }
    };
    for (const ev of ['pointerdown', 'keydown', 'touchstart'] as const) {
      document.addEventListener(ev, on, { passive: true });
    }
  }

  /** The person acted a moment ago (so an event that echoes it should be silent). */
  recentlyActed(withinMs = 1500, now = Date.now()): boolean {
    return now - this.lastGestureAt < withinMs;
  }

  canPlay(cue: SoundCue, now: Date = new Date()): boolean {
    const s = this.settings;
    if (!s.enabled || !s.cues[cue]) return false;
    if (inQuietHours(s.quiet, now)) return false;
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden' && !HIDDEN_TAB_CUES.includes(cue)) {
      return false;
    }
    return now.getTime() - this.lastAt >= MIN_GAP_MS;
  }

  /** Play `cue` if allowed; returns whether a sound was started. */
  play(cue: SoundCue, opts: PlayOptions = {}): boolean {
    const Ctor = audioCtor();
    if (!Ctor) return false;
    if (!opts.preview && !this.canPlay(cue)) return false;
    if (!opts.preview && !opts.longJob && this.recentlyActed()) return false;
    if (!this.ctx) {
      // Created before any gesture the browser keeps it suspended; only a preview (itself a click) may open it.
      if (!this.unlocked && !opts.preview) return false;
      try {
        this.ctx = new Ctor();
        this.unlocked = true;
      } catch {
        return false;
      }
    }
    const ctx = this.ctx;
    if (ctx.state === 'suspended') void ctx.resume?.();
    if (!opts.preview && ctx.state === 'suspended' && !this.unlocked) return false;
    try {
      synthesize(ctx, cue, opts.preview ? Math.max(this.settings.volume, 0.2) : this.settings.volume);
    } catch {
      return false;
    }
    this.lastAt = Date.now();
    return true;
  }

  /** Test hook: forget all state. */
  reset(): void {
    this.ctx = null;
    this.unlocked = false;
    this.lastAt = -Infinity;
    this.lastGestureAt = -Infinity;
    this.settings = DEFAULT_SOUND_SETTINGS;
  }
}

export const soundEngine = new SoundEngine();

export function setSoundSettings(s: SoundSettings): void {
  soundEngine.settings = s;
}

export function playCue(cue: SoundCue, opts?: PlayOptions): boolean {
  return soundEngine.play(cue, opts);
}
