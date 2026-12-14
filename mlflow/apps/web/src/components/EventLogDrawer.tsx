/**
 * Right-side drawer for the live engine event log.
 *
 * Replaced the inline event stream block on the run page with a slide-out
 * panel modeled after how DataRobot / H2O surface activity logs:
 *
 *   - Anchors to the right edge.
 *   - Animated slide-in / slide-out, body scroll locked while open.
 *   - Backdrop click + Escape close.
 *   - Header chip with live/closed status and event count.
 *   - Each event row carries an icon + tone matching its kind so the
 *     log scans visually instead of as a wall of monospace text.
 *
 * Auto-opens once when a run kicks off (status=running) so the user
 * sees activity without having to click anything.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useAuthStore } from '@/state/auth';
import type { WsEvent } from '@/api/types';
import { formatDate, formatDuration, formatInteger } from '@/i18n/format';
import { useModelNames } from '@/hooks/useModelNames';
import { eventMessage } from './eventMessage';
import { lockPageScroll } from '@/hooks/scrollLock';

const AUTH_CLOSE_CODES = new Set([4401, 4403]);
const TERMINAL_SENTINEL = 'run.closed';

// ─── Visual mapping per event kind ─────────────────────────────────────

type Tone = 'accent' | 'success' | 'danger' | 'warn' | 'neutral';

type KindLabel =
  | 'setupStarted'
  | 'setupComplete'
  | 'compareStarted'
  | 'compareFinished'
  | 'training'
  | 'trained'
  | 'modelDone'
  | 'modelFailed'
  | 'tuning'
  | 'tuned'
  | 'predicted'
  | 'warning'
  | 'error';

interface KindMeta {
  /** Catalogue label (`eventLog.kind.*`); null for an unknown kind, shown as-is. */
  label: KindLabel | null;
  /** Raw kind text for unknown kinds. */
  raw?: string;
  tone: Tone;
  icon: 'play' | 'check' | 'x' | 'flag' | 'split' | 'gear' | 'bolt' | 'dot' | 'flask';
}

const KIND_META: Record<string, KindMeta> = {
  'experiment.started': { label: 'setupStarted', tone: 'accent', icon: 'flask' },
  'experiment.fitted': { label: 'setupComplete', tone: 'success', icon: 'check' },
  'model.compare.started': { label: 'compareStarted', tone: 'accent', icon: 'split' },
  'model.compare.finished': { label: 'compareFinished', tone: 'success', icon: 'flag' },
  'model.create.started': { label: 'training', tone: 'accent', icon: 'play' },
  'model.created': { label: 'trained', tone: 'success', icon: 'check' },
  'model.compared': { label: 'modelDone', tone: 'success', icon: 'check' },
  'model.tune.started': { label: 'tuning', tone: 'accent', icon: 'gear' },
  'model.tuned': { label: 'tuned', tone: 'success', icon: 'check' },
  'model.predicted': { label: 'predicted', tone: 'accent', icon: 'bolt' },
  warning: { label: 'warning', tone: 'warn', icon: 'flag' },
  error: { label: 'error', tone: 'danger', icon: 'x' },
};

function metaFor(kind: string, payload: Record<string, unknown> | undefined): KindMeta {
  // Per-model failure events emit kind=model.compared with status=failed —
  // upgrade their tone so they jump out in red.
  if (
    kind === 'model.compared' &&
    payload &&
    (payload as { status?: string }).status === 'failed'
  ) {
    return { label: 'modelFailed', tone: 'danger', icon: 'x' };
  }
  return (
    KIND_META[kind] ?? {
      label: null,
      raw: kind.replaceAll('.', ' '),
      tone: 'neutral',
      icon: 'dot',
    }
  );
}

const TONE_STYLE: Record<Tone, { dot: string; chip: string; ring: string }> = {
  accent: {
    dot: 'bg-accent-500',
    chip: 'bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-300',
    ring: 'ring-accent-200 dark:ring-accent-500/30',
  },
  success: {
    dot: 'bg-success-500',
    chip: 'bg-success-50 text-success-700 dark:bg-success-500/15 dark:text-success-400',
    ring: 'ring-success-200 dark:ring-success-500/30',
  },
  danger: {
    dot: 'bg-danger-500',
    chip: 'bg-danger-50 text-danger-700 dark:bg-danger-500/15 dark:text-danger-400',
    ring: 'ring-danger-200 dark:ring-danger-500/30',
  },
  warn: {
    dot: 'bg-warn-500',
    chip: 'bg-warn-50 text-warn-700 dark:bg-warn-500/15 dark:text-warn-400',
    ring: 'ring-warn-200 dark:ring-warn-500/30',
  },
  neutral: {
    dot: 'bg-ink-400',
    chip: 'bg-ink-100 text-ink-700 dark:bg-ink-800 dark:text-ink-300',
    ring: 'ring-ink-200 dark:ring-ink-700',
  },
};

function EventIcon({ icon }: { icon: KindMeta['icon'] }) {
  const common = {
    width: 14,
    height: 14,
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 2,
    strokeLinecap: 'round' as const,
    strokeLinejoin: 'round' as const,
  };
  switch (icon) {
    case 'play':
      return (
        <svg {...common} aria-hidden>
          <polygon points="5 3 19 12 5 21 5 3" />
        </svg>
      );
    case 'check':
      return (
        <svg {...common} aria-hidden>
          <polyline points="20 6 9 17 4 12" />
        </svg>
      );
    case 'x':
      return (
        <svg {...common} aria-hidden>
          <line x1="18" y1="6" x2="6" y2="18" />
          <line x1="6" y1="6" x2="18" y2="18" />
        </svg>
      );
    case 'flag':
      return (
        <svg {...common} aria-hidden>
          <path d="M4 22V4a4 4 0 0 1 4-4h12l-3 5 3 5H4" />
        </svg>
      );
    case 'split':
      return (
        <svg {...common} aria-hidden>
          <path d="M6 3v18M18 3v18M3 12h18" />
        </svg>
      );
    case 'gear':
      return (
        <svg {...common} aria-hidden>
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 0 1-4 0v-.1a1.7 1.7 0 0 0-1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 0 1 0-4h.1a1.7 1.7 0 0 0 1.5-1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 0 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 0 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" />
        </svg>
      );
    case 'bolt':
      return (
        <svg {...common} aria-hidden>
          <polygon points="13 2 4 14 11 14 11 22 20 10 13 10 13 2" />
        </svg>
      );
    case 'flask':
      return (
        <svg {...common} aria-hidden>
          <path d="M9 2h6v6l5 12a2 2 0 0 1-2 3H6a2 2 0 0 1-2-3l5-12V2z" />
        </svg>
      );
    case 'dot':
      return (
        <svg {...common} aria-hidden>
          <circle cx="12" cy="12" r="2" fill="currentColor" />
        </svg>
      );
  }
}

// ─── Drawer ─────────────────────────────────────────────────────────────

export interface EventLogDrawerProps {
  runId: string;
  open: boolean;
  onClose: () => void;
}

function fmtTime(ts: number): string {
  // The 12 / 24 hour clock follows the interface language.
  return formatDate(ts * 1000, { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function fmtDuration(ms: number | null | undefined): string {
  if (ms == null) return '';
  return formatDuration(ms);
}

/**
 * Stable dedup key for an event. The backend has no per-event UUID, so we
 * compose one from the fields that uniquely identify it. Needed because:
 *   - React StrictMode (dev) mounts effects twice → two WS connections →
 *     two replays of stored events.
 *   - Our own onclose retry can also reconnect, triggering a fresh replay.
 *   - Both backends + clients may race during a reconnect window.
 */
/** Most events kept in memory (older ones are dropped, and the drawer says so). */
const MAX_EVENTS = 1000;

const FOCUSABLE =
  'a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])';

function eventKey(e: WsEvent): string {
  return `${e.kind}|${e.timestamp}|${e.message ?? ''}|${e.duration_ms ?? ''}`;
}

/** One event's text: the localized sentence, with the engine's own message as a detail. */
function EventText({
  event,
  modelName,
}: {
  event: WsEvent;
  modelName: (id: string) => string;
}) {
  const { t } = useTranslation('runs');
  const text = eventMessage(t, event, modelName);
  const raw = event.message?.trim() || null;
  const failure =
    typeof event.payload?.error === 'string' && event.payload.error ? event.payload.error : null;
  if (!text) {
    // Unknown kind, `warning` or `error`: free text, shown as the engine wrote it.
    return raw ? (
      <p className="mt-0.5 text-xs text-ink-600 dark:text-ink-300 break-words">{raw}</p>
    ) : null;
  }
  const details = [raw && raw !== text ? raw : null, failure].filter(
    (d, i, a): d is string => !!d && a.indexOf(d) === i,
  );
  return (
    <>
      <p className="mt-0.5 text-xs text-ink-600 dark:text-ink-300 break-words">{text}</p>
      {details.length > 0 && (
        <details className="mt-0.5 text-[11px] text-ink-500 dark:text-ink-400">
          <summary className="cursor-pointer">{t('eventLog.technicalDetails')}</summary>
          <p className="mt-0.5 font-mono break-words">{details.join(' · ')}</p>
        </details>
      )}
    </>
  );
}

export function EventLogDrawer({ runId, open, onClose }: EventLogDrawerProps) {
  const { t } = useTranslation('runs');
  const accessToken = useAuthStore((s) => s.accessToken);
  // `dropped` counts events pushed out of the capped list, so the drawer can say so.
  const [log, setLog] = useState<{ events: WsEvent[]; dropped: number }>({
    events: [],
    dropped: 0,
  });
  const { events, dropped } = log;
  const [status, setStatus] = useState<'connecting' | 'open' | 'closed' | 'error'>(
    'connecting',
  );
  const [filter, setFilter] = useState<'all' | 'success' | 'failed'>('all');
  const [query, setQuery] = useState('');
  const names = useModelNames();
  const modelName = (id: string) => names.resolve(id) ?? id;
  const tailRef = useRef<HTMLDivElement>(null);

  const panelRef = useRef<HTMLElement>(null);
  // Read through a ref so a new onClose identity does not re-run the focus
  // effect (which would bounce focus back to the opener mid-session).
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  // Body-scroll lock, Escape to close, focus moves in on open, Tab is
  // trapped inside the panel, and focus returns to the opener on close.
  useEffect(() => {
    if (!open) return;
    const opener = document.activeElement as HTMLElement | null;
    const focusables = () =>
      Array.from(
        panelRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? [],
      ).filter((el) => !el.hasAttribute('disabled'));
    (focusables().find((el) => !el.hasAttribute('data-tooltip-trigger')) ?? focusables()[0])?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onCloseRef.current();
        return;
      }
      if (e.key !== 'Tab') return;
      const f = focusables();
      if (f.length === 0) return;
      const firstEl = f[0]!;
      const lastEl = f[f.length - 1]!;
      const active = document.activeElement;
      const inside = !!active && !!panelRef.current?.contains(active);
      if (e.shiftKey && (active === firstEl || !inside)) {
        e.preventDefault();
        lastEl.focus();
      } else if (!e.shiftKey && (active === lastEl || !inside)) {
        e.preventDefault();
        firstEl.focus();
      }
    };
    document.addEventListener('keydown', onKey);
    const unlockScroll = lockPageScroll();
    return () => {
      document.removeEventListener('keydown', onKey);
      unlockScroll();
      if (opener && document.contains(opener)) opener.focus();
    };
  }, [open]);

  // WebSocket: only kept open while the drawer is.
  useEffect(() => {
    if (!open || !runId || !accessToken) return;
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const url = `${proto}//${window.location.host}/api/v1/runs/${runId}/events/ws?token=${encodeURIComponent(accessToken)}`;
    let retried = false;
    let cancelled = false;
    let ws: WebSocket | null = null;

    const connect = () => {
      if (cancelled) return;
      setStatus('connecting');
      ws = new WebSocket(url);
      ws.onopen = () => setStatus('open');
      ws.onmessage = (e) => {
        try {
          const msg = JSON.parse(e.data) as WsEvent;
          if (msg.kind === TERMINAL_SENTINEL) {
            retried = true;
            return;
          }
          setLog((prev) => {
            const key = eventKey(msg);
            if (prev.events.some((p) => eventKey(p) === key)) return prev;
            const next = prev.events.concat(msg);
            if (next.length <= MAX_EVENTS) return { ...prev, events: next };
            return {
              events: next.slice(next.length - MAX_EVENTS),
              dropped: prev.dropped + next.length - MAX_EVENTS,
            };
          });
        } catch {
          /* ignore malformed event */
        }
      };
      ws.onerror = () => setStatus('error');
      ws.onclose = (e) => {
        setStatus('closed');
        if (AUTH_CLOSE_CODES.has(e.code)) return;
        if (!retried && !cancelled) {
          retried = true;
          setTimeout(connect, 500);
        }
      };
    };
    connect();
    return () => {
      cancelled = true;
      ws?.close();
    };
  }, [open, runId, accessToken]);

  // Reset on run change so switching runs doesn't mix streams.
  useEffect(() => {
    setLog({ events: [], dropped: 0 });
  }, [runId]);

  // Auto-scroll to bottom whenever new events land — so live activity
  // is always in view without the user fighting the scroll.
  useEffect(() => {
    if (tailRef.current) {
      tailRef.current.scrollIntoView({ block: 'end' });
    }
  }, [events]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase();
    return events.filter((e) => {
      const payload = (e.payload ?? {}) as Record<string, unknown>;
      const meta = metaFor(e.kind, payload);
      if (filter === 'failed' && meta.tone !== 'danger') return false;
      if (filter === 'success' && meta.tone !== 'success') return false;
      if (!needle) return true;
      const haystack = [
        eventMessage(t, e, modelName),
        meta.label ? t(`eventLog.kind.${meta.label}`) : meta.raw,
        e.message,
      ];
      return haystack.some((h) => h?.toLocaleLowerCase().includes(needle));
    });
    // `modelName` follows the catalogue, which is already part of `names`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [events, filter, query, t, names]);

  if (!open) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[60]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="event-drawer-title"
    >
      <div
        className="absolute inset-0 bg-ink-950/30 backdrop-blur-sm"
        onClick={onClose}
        aria-hidden
      />
      <aside
        ref={panelRef}
        className="absolute top-0 right-0 h-full w-full sm:w-[480px] bg-white dark:bg-ink-950 border-l border-ink-200 dark:border-ink-800 shadow-2xl flex flex-col animate-[slideIn_180ms_ease-out] motion-reduce:animate-none">
        <header className="flex items-start justify-between gap-3 px-5 py-4 border-b border-ink-200 dark:border-ink-800">
          <div>
            <h2
              id="event-drawer-title"
              className="text-sm font-semibold text-ink-900 dark:text-ink-50"
            >
              {t('eventStream.title')}
            </h2>
            <p className="text-xs text-ink-500 dark:text-ink-400 mt-0.5">{t('eventLog.subtitle')}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-ink-500 dark:text-ink-400 hover:text-ink-900 dark:hover:text-ink-50 -mt-1 -mr-1 p-1 rounded hover:bg-ink-100 dark:hover:bg-ink-900"
            aria-label={t('eventLog.closeAria')}
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden
            >
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </header>

        <div className="flex items-center justify-between gap-2 px-5 py-2 border-b border-ink-200 dark:border-ink-800 text-xs">
          <div className="inline-flex rounded-md border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 p-0.5">
            {(['all', 'success', 'failed'] as const).map((k) => (
              <button
                key={k}
                onClick={() => setFilter(k)}
                className={`px-2.5 py-1 rounded font-medium capitalize transition-colors ${
                  filter === k
                    ? 'bg-ink-900 text-white dark:bg-white dark:text-ink-900'
                    : 'text-ink-600 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50'
                }`}
              >
                {t(`eventLog.filter.${k}`)}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <span
              className={
                status === 'open'
                  ? 'pill-accent'
                  : status === 'error'
                    ? 'pill-danger'
                    : 'pill-neutral'
              }
            >
              {t(`liveStatus.${status}`)}
            </span>
            <span className="text-ink-500 dark:text-ink-400 tabular-nums">
              {t('eventStream.events', {
                count: filtered.length,
                n: formatInteger(filtered.length),
              })}
            </span>
          </div>
        </div>

        <div className="px-5 py-2 border-b border-ink-200 dark:border-ink-800">
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label={t('eventLog.search')}
            placeholder={t('eventLog.searchPlaceholder')}
            className="input w-full text-xs"
          />
        </div>

        {/* Announces connection changes only; announcing every event would flood a screen reader. */}
        <div role="status" aria-live="polite" className="sr-only">
          {t('eventLog.status', { status: t(`liveStatus.${status}`) })}
        </div>
        <ol className="flex-1 overflow-y-auto px-3 py-2 space-y-1.5">
          {dropped > 0 && (
            <li className="px-2 py-1 text-[11px] text-ink-500 dark:text-ink-400">
              {t('eventLog.capped', {
                max: formatInteger(MAX_EVENTS),
                dropped: formatInteger(dropped),
              })}
            </li>
          )}
          {filtered.length === 0 && (
            <li className="text-sm text-ink-500 dark:text-ink-400 px-2 py-12 text-center">
              {events.length > 0
                ? t('eventLog.noMatches')
                : status === 'connecting'
                  ? t('eventLog.connecting')
                  : t('eventLog.empty')}
            </li>
          )}
          {filtered.map((e, i) => {
            const meta = metaFor(
              e.kind,
              (e.payload ?? {}) as Record<string, unknown>,
            );
            const tone = TONE_STYLE[meta.tone];
            return (
              <li
                key={`${e.kind}-${e.timestamp}-${i}`}
                className="flex items-start gap-3 px-2 py-2 rounded-md hover:bg-ink-50 dark:hover:bg-ink-900/40"
              >
                <span
                  className={`flex-shrink-0 mt-0.5 inline-flex h-6 w-6 items-center justify-center rounded-full ${tone.chip} ring-2 ${tone.ring}`}
                >
                  <EventIcon icon={meta.icon} />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline gap-2 flex-wrap">
                    <span className="text-xs font-semibold text-ink-900 dark:text-ink-50">
                      {meta.label ? t(`eventLog.kind.${meta.label}`) : meta.raw}
                    </span>
                    <span className="font-mono text-[10px] text-ink-500 dark:text-ink-400">
                      {fmtTime(e.timestamp)}
                    </span>
                    {e.duration_ms != null && (
                      <span className="font-mono text-[10px] text-ink-500 dark:text-ink-400">
                        {fmtDuration(e.duration_ms)}
                      </span>
                    )}
                  </div>
                  <EventText event={e} modelName={modelName} />
                </div>
              </li>
            );
          })}
          <div ref={tailRef} />
        </ol>
      </aside>

      <style>{`
        @keyframes slideIn {
          from { transform: translateX(100%); }
          to { transform: translateX(0); }
        }
      `}</style>
    </div>,
    document.body,
  );
}
