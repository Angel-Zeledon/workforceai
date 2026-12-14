"use client";
import { useEffect } from "react";
import { usePreferences } from "@/lib/preferences";

const TAG: Record<string, string> = { es: "es", en: "en", pt: "pt-BR" };

/** WCAG 3.1.1: the page language follows the person's language, so a screen reader pronounces it right. */
export function LangSync() {
  const locale = usePreferences((s) => s.prefs.locale);
  useEffect(() => { document.documentElement.lang = TAG[locale] ?? "es"; }, [locale]);
  return null;
}
