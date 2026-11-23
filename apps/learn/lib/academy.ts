'use client';

/**
 * Academy client: learner session, API calls and course progress.
 *
 * The API lives on the app origin (`/api/v1/academy`). The session is an
 * opaque bearer token kept in localStorage (memory fallback when storage is
 * blocked), sent in the Authorization header and dropped on expiry or on any
 * 401. Before sign-in, finished steps are kept in localStorage and uploaded
 * after the first sign-in. Spec: docs/superpowers/specs/2026-11-22-academy-design.md.
 */
import { useCallback, useEffect, useState } from 'react';

import type { Locale } from '@/lib/i18n';
import { APP_URL } from '@/lib/urls';

const trim = (s: string) => s.replace(/\/+$/, '');

export const ACADEMY_API = trim(process.env.NEXT_PUBLIC_ACADEMY_API ?? `${APP_URL}/api/v1/academy`);

const SESSION_KEY = 'mlflow-learn:academy:v1';
const PROGRESS_KEY = 'mlflow-learn:academy-progress:v1';
const RETURN_KEY = 'mlflow-learn:academy:return';
const SESSION_EVENT = 'mlflow-learn-academy-session';
const PROGRESS_EVENT = 'mlflow-learn-academy-progress';
const SIGNIN_EVENT = 'mlflow-learn-academy-signin';

// ---------------------------------------------------------------- API types

export interface Learner {
  name: string;
  email: string;
  locale: string;
  created_at: string;
}

export interface Session {
  token: string;
  expires_at: string;
  learner: Learner;
}

export interface ExamRules {
  questions: number;
  pass_score: number;
  time_limit_minutes: number;
  max_attempts: number;
  attempt_window_hours: number;
}

export interface ApiCourse {
  id: string;
  version: number;
  title: { en: string; es: string };
  modules: { id: string; steps: string[] }[];
  exam: ExamRules;
}

export interface Certificate {
  code: string;
  course_id: string;
  course_title: { en: string; es: string };
  name: string;
  email?: string | null;
  issued_at: string;
  score: number;
}

export interface PublicCertificate {
  code: string;
  name: string;
  course_id: string;
  course_title: { en: string; es: string };
  email?: string | null;
  issued_at: string;
  score?: number;
  status: 'valid' | 'revoked';
}

export interface ExamResult {
  attempt_id: string;
  course_id: string;
  submitted_at: string;
  score: number;
  correct: number;
  total: number;
  pass_score: number;
  passed: boolean;
  by_module: { module: string; correct: number; total: number }[];
  by_kind: { kind: 'app' | 'concept'; correct: number; total: number }[];
  review: { steps: string[]; lessons: string[] };
  certificate: Certificate | null;
}

export interface ExamStatus {
  course_id: string;
  rules: ExamRules;
  attempts_left: number;
  next_attempt_at: string | null;
  open_attempt: { id: string; expires_at: string } | null;
  last_result: ExamResult | null;
  certificate: Certificate | null;
}

export interface ExamQuestion {
  id: string;
  type: 'single' | 'multiple';
  prompt: string;
  options: { id: string; text: string }[];
}

export interface Attempt {
  id: string;
  course_id: string;
  locale: string;
  started_at: string;
  expires_at: string;
  time_limit_minutes: number;
  questions: ExamQuestion[];
  /** The server's clock when the attempt was sent: the countdown runs against it. */
  server_now?: string;
  /** Answers saved on the server so far (resume after a reload). */
  answers?: Record<string, string[]>;
}

export type AttemptState = { status: 'open'; attempt: Attempt } | { status: 'submitted' | 'expired'; result: ExamResult };

// ------------------------------------------------------------------- errors

export class AcademyError extends Error {
  status: number;
  code: string;
  retryAfter: number | null;
  detail: Record<string, unknown> | null;

  constructor(init: { status: number; code: string; message: string; retryAfter?: number | null; detail?: Record<string, unknown> | null }) {
    super(init.message);
    this.name = 'AcademyError';
    this.status = init.status;
    this.code = init.code;
    this.retryAfter = init.retryAfter ?? null;
    this.detail = init.detail ?? null;
  }
}

export function isAcademyError(e: unknown): e is AcademyError {
  return e instanceof AcademyError;
}

function parseRetryAfter(v: string | null): number | null {
  if (!v) return null;
  const n = Number(v);
  if (Number.isFinite(n)) return Math.max(0, Math.ceil(n));
  const at = Date.parse(v);
  return Number.isFinite(at) ? Math.max(0, Math.ceil((at - Date.now()) / 1000)) : null;
}

async function toError(res: Response): Promise<AcademyError> {
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  const detail = body && typeof body === 'object' ? (body as { detail?: unknown }).detail : undefined;
  let code = `http_${res.status}`;
  let message = res.statusText || `HTTP ${res.status}`;
  let extra: Record<string, unknown> | null = null;
  if (typeof detail === 'string') {
    message = detail;
  } else if (Array.isArray(detail)) {
    code = 'validation';
  } else if (detail && typeof detail === 'object') {
    extra = detail as Record<string, unknown>;
    if (typeof extra.code === 'string') code = extra.code;
    if (typeof extra.message === 'string') message = extra.message;
  }
  if (res.status === 422 && code === `http_422`) code = 'validation';
  return new AcademyError({ status: res.status, code, message, retryAfter: parseRetryAfter(res.headers.get('Retry-After')), detail: extra });
}

// ------------------------------------------------------------------ session

let memorySession: Session | null = null;
let storageBroken = false;

function validSession(v: unknown): Session | null {
  if (!v || typeof v !== 'object') return null;
  const s = v as Partial<Session>;
  if (typeof s.token !== 'string' || !s.token || typeof s.expires_at !== 'string' || !s.learner) return null;
  const exp = Date.parse(s.expires_at);
  if (!Number.isFinite(exp) || exp <= Date.now()) return null;
  return s as Session;
}

export function loadSession(): Session | null {
  if (typeof window === 'undefined') return null;
  let raw: unknown = memorySession;
  if (!storageBroken) {
    try {
      const text = window.localStorage.getItem(SESSION_KEY);
      raw = text ? JSON.parse(text) : null;
    } catch {
      raw = memorySession;
    }
  }
  const s = validSession(raw);
  if (!s && raw) clearSession();
  return s;
}

function emit(name: string, detail?: unknown) {
  window.dispatchEvent(new CustomEvent(name, { detail }));
}

export function saveSession(s: Session) {
  memorySession = s;
  try {
    window.localStorage.setItem(SESSION_KEY, JSON.stringify(s));
  } catch {
    storageBroken = true;
  }
  serverProgress.clear();
  emit(SESSION_EVENT);
}

export function clearSession() {
  const had = memorySession !== null || hasStoredSession();
  memorySession = null;
  try {
    window.localStorage.removeItem(SESSION_KEY);
  } catch {
    // storage blocked: the memory copy is gone already
  }
  serverProgress.clear();
  if (had) emit(SESSION_EVENT);
}

function hasStoredSession(): boolean {
  try {
    return window.localStorage.getItem(SESSION_KEY) !== null;
  } catch {
    return false;
  }
}

/** Current learner session; `ready` turns true after hydration. */
export function useAcademySession(): { session: Session | null; ready: boolean } {
  const [state, setState] = useState<{ session: Session | null; ready: boolean }>({ session: null, ready: false });
  useEffect(() => {
    const sync = () => setState({ session: loadSession(), ready: true });
    sync();
    const onStorage = (e: StorageEvent) => {
      if (e.key === SESSION_KEY || e.key === null) sync();
    };
    window.addEventListener(SESSION_EVENT, sync);
    window.addEventListener('storage', onStorage);
    return () => {
      window.removeEventListener(SESSION_EVENT, sync);
      window.removeEventListener('storage', onStorage);
    };
  }, []);
  return state;
}

export function firstName(name: string | undefined | null): string {
  return (name ?? '').trim().split(/\s+/)[0] ?? '';
}

// -------------------------------------------------------------------- fetch

async function send(path: string, init: RequestInit & { json?: unknown }, accept: string): Promise<Response> {
  const { json, headers: extraHeaders, ...rest } = init;
  const headers = new Headers(extraHeaders);
  headers.set('Accept', accept);
  const session = loadSession();
  if (session) headers.set('Authorization', `Bearer ${session.token}`);
  let body = rest.body;
  if (json !== undefined) {
    headers.set('Content-Type', 'application/json');
    body = JSON.stringify(json);
  }
  let res: Response;
  try {
    res = await fetch(`${ACADEMY_API}${path}`, {
      ...rest,
      method: rest.method ?? (body !== undefined && body !== null ? 'POST' : 'GET'),
      headers,
      body,
      credentials: 'omit',
      cache: 'no-store',
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e;
    throw new AcademyError({ status: 0, code: 'network', message: e instanceof Error ? e.message : 'Network error' });
  }
  if (!res.ok) {
    const err = await toError(res);
    if (res.status === 401) clearSession();
    throw err;
  }
  return res;
}

/** JSON call to the academy API (bearer token added when signed in). */
export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const res = await send(path, init, 'application/json');
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  if (!text) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new AcademyError({ status: res.status, code: 'bad_response', message: 'Invalid JSON from the server' });
  }
}

function filenameFrom(disposition: string | null): string | null {
  if (!disposition) return null;
  const star = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i.exec(disposition);
  if (star) {
    try {
      return decodeURIComponent(star[1].trim().replace(/^"|"$/g, ''));
    } catch {
      // fall through to the plain parameter
    }
  }
  const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(disposition);
  return plain ? plain[1].trim() : null;
}

/** Fetch the (public) certificate PDF and save it through an object URL. */
export async function downloadCertificatePdf(code: string, locale: Locale): Promise<void> {
  const res = await send(`/certificates/${encodeURIComponent(code)}/pdf?locale=${locale}`, {}, 'application/pdf');
  const blob = await res.blob();
  const name = filenameFrom(res.headers.get('Content-Disposition')) ?? `mlflow-certificate-${code}.pdf`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.rel = 'noopener';
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

let coursesPromise: Promise<ApiCourse[]> | null = null;

/** Public course list with exam rules (cached for the page view). */
export function fetchApiCourses(): Promise<ApiCourse[]> {
  if (!coursesPromise) {
    coursesPromise = api<{ courses: ApiCourse[] }>('/courses').then((r) => r?.courses ?? []);
    coursesPromise.catch(() => {
      coursesPromise = null;
    });
  }
  return coursesPromise;
}

export function useApiCourse(courseId: string): ApiCourse | null {
  const [course, setCourse] = useState<ApiCourse | null>(null);
  useEffect(() => {
    let alive = true;
    fetchApiCourses()
      .then((all) => {
        if (alive) setCourse(all.find((c) => c.id === courseId) ?? null);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [courseId]);
  return course;
}

export async function signOut(): Promise<void> {
  try {
    if (loadSession()) await api('/auth/signout', { method: 'POST' });
  } catch {
    // the token is dropped locally either way
  } finally {
    clearSession();
  }
}

// ------------------------------------------------------------ sign-in modal

export type SignInTab = 'signup' | 'signin';

/** Open the sign-in dialog (mounted once in the header). */
export function openSignIn(tab: SignInTab = 'signin') {
  emit(SIGNIN_EVENT, { tab });
}

export function onOpenSignIn(handler: (tab: SignInTab) => void): () => void {
  const fn = (e: Event) => handler(((e as CustomEvent<{ tab?: SignInTab }>).detail?.tab ?? 'signin') as SignInTab);
  window.addEventListener(SIGNIN_EVENT, fn);
  return () => window.removeEventListener(SIGNIN_EVENT, fn);
}

function safePath(p: unknown): string | null {
  if (typeof p !== 'string' || !p.startsWith('/') || p.startsWith('//') || p.includes('\\')) return null;
  return p;
}

/** Remember where the learner was, so the magic link brings them back. */
export function saveReturnPath(path: string) {
  const p = safePath(path);
  if (!p || p.includes('/courses/signin')) return;
  try {
    window.localStorage.setItem(RETURN_KEY, p);
  } catch {
    // best effort
  }
}

export function takeReturnPath(): string | null {
  try {
    const p = safePath(window.localStorage.getItem(RETURN_KEY));
    window.localStorage.removeItem(RETURN_KEY);
    return p;
  } catch {
    return null;
  }
}

// ----------------------------------------------------------------- progress

type LocalProgress = Record<string, string[]>;

function readLocal(): LocalProgress {
  try {
    const raw = window.localStorage.getItem(PROGRESS_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : {};
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const out: LocalProgress = {};
    for (const [k, v] of Object.entries(parsed as Record<string, unknown>)) {
      if (Array.isArray(v)) out[k] = v.map(String);
    }
    return out;
  } catch {
    return {};
  }
}

function writeLocal(all: LocalProgress) {
  try {
    if (Object.keys(all).length) window.localStorage.setItem(PROGRESS_KEY, JSON.stringify(all));
    else window.localStorage.removeItem(PROGRESS_KEY);
  } catch {
    // storage unavailable: progress lives for this page view only
  }
}

function setLocalStep(course: string, key: string, done: boolean) {
  const all = readLocal();
  const set = new Set(all[course] ?? []);
  if (done) set.add(key);
  else set.delete(key);
  if (set.size) all[course] = [...set];
  else delete all[course];
  writeLocal(all);
  emit(PROGRESS_EVENT, { course });
}

const stepPath = (course: string, key: string) =>
  `/me/progress/${encodeURIComponent(course)}/${key.split('/').map(encodeURIComponent).join('/')}`;

/**
 * Upload steps finished before sign-in, then forget them locally. Steps the
 * server rejects (unknown step, 4xx) are dropped; network and 5xx failures
 * stay local for the next try.
 */
export async function uploadLocalProgress(onlyCourse?: string): Promise<void> {
  const all = readLocal();
  const courses = onlyCourse ? [onlyCourse] : Object.keys(all);
  let changed = false;
  for (const course of courses) {
    const keys = all[course];
    if (!keys?.length) continue;
    const left: string[] = [];
    for (const key of keys) {
      try {
        await api(stepPath(course, key), { method: 'PUT' });
        serverProgress.get(course)?.add(key);
      } catch (e) {
        if (isAcademyError(e) && e.status === 401) return;
        if (!isAcademyError(e) || e.status === 0 || e.status === 429 || e.status >= 500) left.push(key);
      }
    }
    const fresh = readLocal();
    if (left.length) fresh[course] = left;
    else delete fresh[course];
    writeLocal(fresh);
    changed = true;
  }
  if (changed) emit(PROGRESS_EVENT, { course: onlyCourse });
}

const serverProgress = new Map<string, Set<string>>();
const inflight = new Map<string, Promise<void>>();

function loadServerProgress(course: string): Promise<void> {
  const running = inflight.get(course);
  if (running) return running;
  const p = (async () => {
    await uploadLocalProgress(course);
    const r = await api<{ courses: Record<string, string[]> }>(`/me/progress?course=${encodeURIComponent(course)}`);
    serverProgress.set(course, new Set(r?.courses?.[course] ?? []));
    emit(PROGRESS_EVENT, { course });
  })().finally(() => inflight.delete(course));
  inflight.set(course, p);
  return p;
}

export interface CourseProgress {
  /** `module/step` keys marked as done. */
  done: Set<string>;
  /** True once the progress for the current session state is known. */
  ready: boolean;
  signedIn: boolean;
  toggle: (key: string, done: boolean) => Promise<void>;
}

/** Finished steps of a course: from the API when signed in, else from this browser. */
export function useCourseProgress(course: string): CourseProgress {
  const { session, ready: sessionReady } = useAcademySession();
  const token = session?.token ?? null;
  const [done, setDone] = useState<Set<string>>(() => new Set());
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (!sessionReady) return;
    let alive = true;
    const sync = () => {
      if (!alive) return;
      if (token) {
        const s = serverProgress.get(course);
        if (s) {
          setDone(new Set(s));
          setReady(true);
        }
      } else {
        setDone(new Set(readLocal()[course] ?? []));
        setReady(true);
      }
    };
    setReady(false);
    sync();
    if (token && !serverProgress.has(course)) {
      loadServerProgress(course)
        .then(sync)
        .catch(() => {
          if (alive) setReady(true);
        });
    }
    const onEvent = (e: Event) => {
      const c = (e as CustomEvent<{ course?: string }>).detail?.course;
      if (!c || c === course) sync();
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key === PROGRESS_KEY && !token) sync();
    };
    window.addEventListener(PROGRESS_EVENT, onEvent);
    window.addEventListener('storage', onStorage);
    return () => {
      alive = false;
      window.removeEventListener(PROGRESS_EVENT, onEvent);
      window.removeEventListener('storage', onStorage);
    };
  }, [course, token, sessionReady]);

  const toggle = useCallback(
    async (key: string, value: boolean) => {
      if (!loadSession()) {
        setLocalStep(course, key, value);
        return;
      }
      const set = serverProgress.get(course) ?? new Set<string>();
      serverProgress.set(course, set);
      const before = set.has(key);
      if (value) set.add(key);
      else set.delete(key);
      emit(PROGRESS_EVENT, { course });
      try {
        await api(stepPath(course, key), { method: value ? 'PUT' : 'DELETE' });
      } catch (e) {
        if (before) set.add(key);
        else set.delete(key);
        emit(PROGRESS_EVENT, { course });
        throw e;
      }
    },
    [course],
  );

  return { done, ready, signedIn: !!token, toggle };
}

// ----------------------------------------------------------------- helpers

export function formatDate(iso: string, locale: Locale, withTime = false): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat(locale === 'es' ? 'es-ES' : 'en-GB', {
    dateStyle: 'long',
    ...(withTime ? { timeStyle: 'short' } : {}),
  }).format(d);
}

export function percent(x: number): number {
  return Math.round(x * 100);
}

/** `MLF-XXXX-XXXX` (or the older 12-character form) from any case, with or without dashes; null when it cannot be one. */
export function normalizeCode(input: string): string | null {
  let s = input.toUpperCase().replace(/[^0-9A-Z]/g, '');
  if (s.startsWith('MLF')) s = s.slice(3);
  // New codes are MLF-XXXX-XXXX; older certificates have a third group.
  if (s.length !== 8 && s.length !== 12) return null;
  return `MLF-${s.match(/.{4}/g)!.join('-')}`;
}
