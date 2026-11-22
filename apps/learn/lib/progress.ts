'use client';

/**
 * Reader progress, kept in this browser only (localStorage, best effort:
 * a private window or blocked storage simply starts empty on every visit).
 */
import { useEffect, useState } from 'react';

const KEY = 'mlflow-learn:progress:v1';
const EVENT = 'mlflow-learn-progress';

export interface LessonProgress {
  done?: boolean;
  /** Best quiz score as a fraction 0..1. */
  quiz?: number;
  at?: string;
}

export type Progress = Record<string, LessonProgress>;

export function readProgress(): Progress {
  try {
    const raw = window.localStorage.getItem(KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === 'object' ? (parsed as Progress) : {};
  } catch {
    return {};
  }
}

export function updateLesson(slug: string, patch: LessonProgress) {
  const all = readProgress();
  all[slug] = { ...all[slug], ...patch, at: new Date().toISOString() };
  try {
    window.localStorage.setItem(KEY, JSON.stringify(all));
  } catch {
    // storage unavailable: progress lives for this page view only
  }
  window.dispatchEvent(new CustomEvent<Progress>(EVENT, { detail: all }));
}

/** Live progress map; empty during prerender and until hydration. */
export function useProgress(): Progress {
  const [p, setP] = useState<Progress>({});
  useEffect(() => {
    setP(readProgress());
    const onLocal = (e: Event) => setP({ ...((e as CustomEvent<Progress>).detail ?? readProgress()) });
    const onStorage = (e: StorageEvent) => {
      if (e.key === KEY) setP(readProgress());
    };
    window.addEventListener(EVENT, onLocal);
    window.addEventListener('storage', onStorage);
    return () => {
      window.removeEventListener(EVENT, onLocal);
      window.removeEventListener('storage', onStorage);
    };
  }, []);
  return p;
}
