"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { chatPrivacyApi } from "@/lib/chatPrivacyApi";
import { DEFAULT_COUNTRY, MAX_BASIS, canSaveRule, normCountry, sortRules } from "@/lib/chatPrivacyLogic";
import { useMyFunctions } from "@/lib/useMyFunctions";
import { Btn } from "../ui";
import { Field, Notice, Panel, inputCls, useErrText, useLoad } from "./AdminParts";

/**
 * Reading the employees' chats (Cumplimiento): by default nobody but the owner of a chat reads it. Here the company records,
 * per country (or for everybody else with «*»), whether Cumplimiento may read them and on which legal basis (the law, the
 * agreement with the workers' representatives), and whether the employee sees every read. Every change is audited.
 * Server: /settings/chat-read (Cumplimiento).
 */
export function AdminChatRead() {
  const { t } = useT();
  const errText = useErrText();
  const held = useMyFunctions();
  const allowed = held === null || held.includes("compliance");
  const { data, err, reload } = useLoad(() => (allowed ? chatPrivacyApi.settings() : Promise.resolve({ rules: [], countries: {}, default_mode: "none" })));
  const [country, setCountry] = useState("*");
  const [mode, setMode] = useState("legal_basis");
  const [basis, setBasis] = useState("");
  const [notify, setNotify] = useState(true);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  if (!allowed) return null;

  const save = async () => {
    setMsg(null);
    try {
      await chatPrivacyApi.saveRule({ country: normCountry(country), mode, legal_basis: mode === "none" ? "" : basis.trim(), notify_employee: mode === "none" ? false : notify });
      setMsg({ kind: "ok", text: t("chatread.saved" ) }); setBasis(""); reload();
    } catch (e) { setMsg({ kind: "err", text: errText(e) }); }
  };
  const remove = async (c: string) => {
    setMsg(null);
    try { await chatPrivacyApi.removeRule(c); reload(); } catch (e) { setMsg({ kind: "err", text: errText(e) }); }
  };
  const rules = sortRules(data?.rules ?? []);
  return (
    <Panel title={t("chatread.title")} help="chatNotice" body={t("chatread.body")}>
      <div data-testid="adm-chat-read" className="space-y-3">
        {err && <Notice kind="err">{err}</Notice>}
        <ul className="divide-y divide-line rounded-[10px] border border-line text-[12.5px]" data-testid="adm-chat-read-rules">
          {rules.length === 0 && <li className="px-3 py-2 text-mute">{t("chatread.none")}</li>}
          {rules.map((r) => (
            <li key={r.country} className="flex flex-wrap items-center gap-2 px-3 py-2" data-testid={`adm-chat-read-rule-${r.country}`}>
              <b className="text-ink">{r.country === DEFAULT_COUNTRY ? t("chatread.everybody") : r.country}</b>
              <span className="rounded-full bg-accent/10 px-2 py-0.5 text-[11px] font-semibold text-accent">{t(r.mode === "legal_basis" ? "chatread.mode.legal" : "chatread.mode.none")}</span>
              {r.mode === "legal_basis" && <span className="min-w-0 flex-1 truncate text-ink2" title={r.legal_basis}>{r.legal_basis}</span>}
              <Btn kind="ghost" onClick={() => void remove(r.country)} data-testid={`adm-chat-read-remove-${r.country}`}>{t("chatread.remove")}</Btn>
            </li>
          ))}
        </ul>
        <div className="grid gap-2 sm:grid-cols-2">
          <Field label={t("chatread.country")} hint={t("chatread.countryHint")}>
            <input className={inputCls} value={country} maxLength={2} onChange={(e) => setCountry(e.target.value)} data-testid="adm-chat-read-country" />
          </Field>
          <Field label={t("chatread.mode")}>
            <select className={inputCls} value={mode} onChange={(e) => setMode(e.target.value)} data-testid="adm-chat-read-mode">
              <option value="none">{t("chatread.mode.none")}</option>
              <option value="legal_basis">{t("chatread.mode.legal")}</option>
            </select>
          </Field>
        </div>
        {mode === "legal_basis" && (
          <>
            <Field label={t("chatread.basis")} hint={t("chatread.basisHint")}>
              <textarea rows={3} maxLength={MAX_BASIS} value={basis} onChange={(e) => setBasis(e.target.value)} data-testid="adm-chat-read-basis"
                className="w-full rounded-[10px] border border-line bg-panel px-2 py-1.5 text-[13px] text-ink" />
            </Field>
            <label className="flex items-center gap-2 text-[13px] text-ink"><input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} data-testid="adm-chat-read-notify" />{t("chatread.notify")}</label>
          </>
        )}
        {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
        <div><Btn kind="primary" disabled={!canSaveRule(country, mode, basis)} onClick={() => void save()} data-testid="adm-chat-read-save">{t("chatread.save")}</Btn></div>
      </div>
    </Panel>
  );
}
