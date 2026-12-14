"use client";
import { useCallback, useEffect, useState } from "react";
import { useT, fmtDateTime } from "@/lib/i18n";
import { usePreferences } from "@/lib/preferences";
import { API_URL, LANDING_URL, trustUrl } from "@/lib/config";
import { Brand } from "../landing/Brand";
import { LegalLinks } from "../auth/LegalLinks";
import {
  COMPONENT_IDS, normalizeStatus, openIncidents, pastIncidents, unreachable,
  type ComponentState, type PublicStatus, type StatusIncident,
} from "@/lib/publicStatusLogic";

/**
 * Public status page. No sign-in, no internal detail: each component is operational, degraded or down, plus the incidents the
 * operator published. State is always words and a symbol, never color alone. It refreshes itself every minute.
 */
const REFRESH_MS = 60_000;

const TONE: Record<ComponentState, string> = {
  operational: "border-ok/40 bg-ok/10 text-ok",
  degraded: "border-warn/40 bg-warn/10 text-warn",
  down: "border-err/40 bg-err/10 text-err",
  unknown: "border-line bg-panel2 text-mute",
};
const SYMBOL: Record<ComponentState, string> = { operational: "✓", degraded: "!", down: "✕", unknown: "?" };

function Badge({ state, label }: { state: ComponentState; label: string }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium ${TONE[state]}`}>
      <span aria-hidden="true">{SYMBOL[state]}</span>{label}
    </span>
  );
}

function Incident({ i, comps }: { i: StatusIncident; comps: (id: string) => string }) {
  const { t, locale } = useT();
  return (
    <li className="rounded-xl border border-line p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-ink">{i.title}</h3>
        <span className="rounded-md bg-panel2 px-2 py-0.5 text-xs text-ink2">{t(`status.impact.${i.impact}`)}</span>
        <span className="rounded-md bg-accent-soft px-2 py-0.5 text-xs text-accent">{t(`status.incidentState.${i.state}`)}</span>
      </div>
      {i.body && <p className="mt-2 whitespace-pre-line text-sm text-ink2">{i.body}</p>}
      <p className="mt-2 text-xs text-mute">
        {i.started_at && <span>{t("status.since", { date: fmtDateTime(i.started_at) })}</span>}
        {i.resolved_at && <span> · {t("status.resolvedAt", { date: fmtDateTime(i.resolved_at) })}</span>}
        {i.components.length > 0 && <span> · {t("status.affects", { list: i.components.map(comps).join(", ") })}</span>}
      </p>
    </li>
  );
}

export function StatusScreen() {
  const { t, locale } = useT();
  const hydrate = usePreferences((s) => s.hydrate);
  const [status, setStatus] = useState<PublicStatus | null>(null);
  const load = useCallback(async () => {
    try {
      const r = await fetch(`${API_URL}/status`, { cache: "no-store" });
      if (!r.ok) throw new Error("status");
      setStatus(normalizeStatus(await r.json()));
    } catch {
      setStatus(unreachable());
    }
  }, []);
  useEffect(() => { hydrate(); }, [hydrate]);
  useEffect(() => {
    void load();
    const id = setInterval(() => void load(), REFRESH_MS);
    return () => clearInterval(id);
  }, [load]);

  const name = (id: string) => (COMPONENT_IDS as readonly string[]).includes(id) ? t(`status.comp.${id}`) : id;
  const open = status ? openIncidents(status) : [];
  const past = status ? pastIncidents(status) : [];
  const failed = status !== null && status.updatedAt === "";

  return (
    <div className="min-h-screen bg-bg">
      <header className="border-b border-line">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-4 py-4">
          <a href={LANDING_URL} aria-label={t("brand.name")}><Brand /></a>
          <a className="inline-block py-2 text-sm text-accent hover:underline" href={trustUrl(locale) || LANDING_URL}>{t("status.trustLink")}</a>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-3xl px-4 py-8">
        <h1 className="text-2xl font-semibold text-ink">{t("status.title")}</h1>
        <p className="mt-1 text-sm text-ink2">{t("status.lead")}</p>

        <section aria-labelledby="st-now" className="mt-6">
          <h2 id="st-now" className="sr-only">{t("status.now")}</h2>
          {/* One live region: a screen reader hears the overall state when it changes, not every refresh. */}
          <div role="status" aria-live="polite" className={`rounded-xl border p-4 ${TONE[status?.overall ?? "unknown"]}`}>
            <p className="text-base font-semibold">
              <span aria-hidden="true">{SYMBOL[status?.overall ?? "unknown"]} </span>
              {status ? t(`status.overall.${status.overall}`) : t("status.loading")}
            </p>
            {failed && <p className="mt-1 text-sm">{t("status.unreachable")}</p>}
          </div>
          {status && !failed && <p className="mt-2 text-xs text-mute">{t("status.updated", { time: fmtDateTime(status.updatedAt) })}</p>}

          <ul className="mt-4 divide-y divide-line rounded-xl border border-line">
            {(status?.components ?? []).map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-3 px-4 py-3">
                <span className="text-sm text-ink">{name(c.id)}</span>
                <Badge state={c.state} label={t(`status.state.${c.state}`)} />
              </li>
            ))}
          </ul>
          <button type="button" onClick={() => void load()} className="mt-3 inline-flex min-h-[44px] items-center rounded-lg border border-line px-3 text-sm text-ink hover:bg-panel2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
            {t("status.refresh")}
          </button>
        </section>

        <section aria-labelledby="st-open" className="mt-8">
          <h2 id="st-open" className="text-lg font-semibold text-ink">{t("status.incidentsOpen")}</h2>
          {status && open.length === 0 && <p className="mt-2 text-sm text-ink2">{t("status.incidentsNone")}</p>}
          <ul className="mt-3 space-y-3">{open.map((i) => <Incident key={i.id} i={i} comps={name} />)}</ul>
        </section>

        <section aria-labelledby="st-past" className="mt-8">
          <h2 id="st-past" className="text-lg font-semibold text-ink">{t("status.incidentsPast")}</h2>
          {status && past.length === 0 && <p className="mt-2 text-sm text-ink2">{t("status.pastNone")}</p>}
          <ul className="mt-3 space-y-3">{past.map((i) => <Incident key={i.id} i={i} comps={name} />)}</ul>
        </section>

        <p className="mt-10 border-t border-line pt-4 text-xs text-mute">{t("status.note")}</p>
        <LegalLinks pages={["terms", "privacy", "cookies", "imprint"]} className="mt-8 justify-center" />
      </main>
    </div>
  );
}
