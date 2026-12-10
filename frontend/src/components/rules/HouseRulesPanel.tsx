"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { houseRulesApi } from "@/lib/houseRulesApi";
import { RULES_TOPICS, charCount, restorable, rulesIssue, rulesLeft, versionKind, type RulesScope, type RulesVersion, type RulesView } from "@/lib/houseRulesLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";
import { PiiModeControl } from "./PiiModeControl";
import { DlpPanel } from "./DlpPanel";
import { TriggersPanel } from "./TriggersPanel";
import { ZeroRetentionControl } from "../settings/DataProtectionSettings";
import { useMyFunctions } from "@/lib/useMyFunctions";

/** "Cómo trabajamos": the instructions every agent follows. Direction edits the company's and the responsible of a
 *  department edits theirs (the server says who: `can_write`); everybody else reads them. Each save is a version
 *  (who and when) and an earlier one can be brought back. */
export function HouseRulesPanel({ scope, refId = "", title }: { scope: RulesScope; refId?: string; title?: string }) {
  const { t } = useT();
  const held = useMyFunctions();
  const [view, setView] = useState<RulesView | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [history, setHistory] = useState<RulesVersion[] | null>(null);
  const [showHistory, setShowHistory] = useState(false);

  const load = useCallback(() => {
    setError(null);
    houseRulesApi.get(scope, refId).then((v) => { setView(v); setText(v.body); })
      .catch((e) => setError(errorText(e, { fallbackKey: "rules.err.load" })));
  }, [scope, refId]);
  useEffect(load, [load]);

  const loadHistory = useCallback(() => {
    houseRulesApi.history(scope, refId).then(setHistory).catch((e) => setError(errorText(e, { fallbackKey: "rules.err.load" })));
  }, [scope, refId]);
  useEffect(() => { if (view?.can_write && showHistory) loadHistory(); }, [view?.can_write, showHistory, loadHistory]);

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setError(null); setDone(null);
    try { await fn(); setDone(ok); load(); if (showHistory) loadHistory(); } catch (e) { setError(errorText(e, { fallbackKey: "rules.err.save" })); } finally { setBusy(false); }
  };

  if (!view) {
    return error
      ? <div role="alert" data-testid="rules-error" className="text-[12.5px] font-semibold text-red-600">{error} <button type="button" onClick={load} className="underline">{t("org.retry")}</button></div>
      : <div className="text-[12.5px] text-mute">{t("org.loading")}</div>;
  }
  const max = view.max_chars;
  const issue = rulesIssue(text, view.body, max);
  const left = rulesLeft(text, max);
  const company = scope === "company";
  const name = title ?? (company ? t("rules.company.name") : view.name);

  return (
    <div className="grid gap-3" data-testid={`rules-${scope}`}>
      <div>
        <h3 className="text-[14px] font-semibold text-ink">{t("rules.title")} · {name}</h3>
        <p className="mt-0.5 text-[12.5px] leading-snug text-mute">{view.can_write ? t(company ? "rules.company.intro" : "rules.office.intro", { name }) : t(company ? "rules.company.read" : "rules.office.read", { name })}</p>
      </div>

      {view.can_write ? (
        <div className="grid gap-2">
          <textarea data-testid="rules-text" value={text} onChange={(e) => { setText(e.target.value); setDone(null); }} rows={9} aria-label={t("rules.title")}
            placeholder={company ? t("rules.company.placeholder") : t("rules.office.placeholder")} className={`${inputCls} resize-y leading-relaxed`} />
          {!text.trim() && !view.body && (
            <ul className="flex flex-wrap gap-1.5" aria-label={t("rules.topics")}>
              {RULES_TOPICS.map((k) => <li key={k} className="rounded-full border border-line px-2.5 py-0.5 text-[11.5px] text-mute">{t(`rules.topic.${k}`)}</li>)}
            </ul>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span data-testid="rules-counter" className={`text-[11.5px] ${left < 0 ? "font-semibold text-red-600" : "text-mute"}`}>
              {left < 0 ? t("rules.over", { n: -left, max }) : t("rules.left", { n: charCount(text), max })}
            </span>
            <button type="button" data-testid="rules-save" disabled={busy || issue !== null} className={btnPrimary}
              onClick={() => void act(() => houseRulesApi.save(scope, refId, text), t("rules.saved"))}>{busy ? t("rules.saving") : t("rules.save")}</button>
          </div>
          <p className="rounded-lg bg-panel2/60 px-3 py-2 text-[12px] leading-snug text-mute">{t("rules.platformFirst")}</p>
        </div>
      ) : view.body ? (
        <p data-testid="rules-body" className="whitespace-pre-wrap rounded-lg border border-line bg-panel2/60 px-3 py-2.5 text-[13px] leading-relaxed text-ink">{view.body}</p>
      ) : (
        <p data-testid="rules-empty" className="rounded-lg border border-dashed border-line px-3 py-4 text-center text-[12.5px] text-mute">{t("rules.empty")}</p>
      )}

      {!company && refId && <PiiModeControl officeId={refId} />}
      {!company && refId && <DlpPanel officeId={refId} />}
      {!company && refId && <TriggersPanel officeId={refId} />}
      {!company && refId && <ZeroRetentionControl officeId={refId} canChange={held === null || held.includes("platform") || held.includes("compliance")} />}

      {view.version > 0 && <p className="text-[11.5px] text-mute">{t("rules.last", { who: view.author_name || t("rules.someone"), when: view.updated_at ? fmtDateTime(view.updated_at) : "", n: view.version })}</p>}
      {error && <div role="alert" data-testid="rules-error" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
      {done && <div role="status" data-testid="rules-done" className="text-[12.5px] font-semibold text-emerald-700">{done}</div>}

      {view.can_write && view.version > 0 && (
        <div className="grid gap-2">
          <div><button type="button" data-testid="rules-history-toggle" aria-expanded={showHistory} onClick={() => setShowHistory((s) => !s)} className={btnGhost}>{showHistory ? t("rules.history.hide") : t("rules.history.show")}</button></div>
          {showHistory && (
            <ul data-testid="rules-history" className="grid gap-1.5">
              {!history && <li className="text-[12px] text-mute">{t("org.loading")}</li>}
              {history?.map((v, i) => (
                <li key={v.id} className="rounded-lg border border-line bg-panel px-3 py-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[12.5px] font-semibold text-ink">{t("rules.version", { n: v.version })}{i === 0 ? ` · ${t("rules.current")}` : ""}</span>
                    {restorable(history).includes(v) && (
                      <button type="button" data-testid={`rules-restore-${v.version}`} disabled={busy} className={btnGhost}
                        onClick={() => void act(() => houseRulesApi.restore(scope, refId, v.version), t("rules.restored", { n: v.version }))}>{t("rules.restore")}</button>
                    )}
                  </div>
                  <p className="text-[11.5px] text-mute">{v.author_name || t("rules.someone")} · {fmtDateTime(v.created_at)}{versionKind(v) === "restored" ? ` · ${t("rules.kind.restored", { n: v.restored_from ?? 0 })}` : ""}</p>
                  <p className="mt-1 line-clamp-3 whitespace-pre-wrap text-[12px] text-ink2">{v.body || t("rules.cleared")}</p>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
