"use client";
import { useState } from "react";
import { call } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import type { OfficeAction } from "@/lib/officesLogic";
import { btnGhost, btnPrimary } from "../org/shared";

/** The responsible of a department invites a person to it (as a member, never as administrator or responsible) when
 *  the direction delegated that. Without the delegation there is no button, only «Lo hace la dirección». */
export function LeadInvite({ officeId, action }: { officeId: string; action: OfficeAction }) {
  const { t } = useT();
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [link, setLink] = useState("");
  const [copied, setCopied] = useState(false);
  const [err, setErr] = useState("");
  if (action === "none") return null;
  if (action === "byDirection") return <p data-testid="office-invite-by-direction" className="text-[12.5px] text-mute">{t("deleg.byDirection.invite")}</p>;
  const send = async () => {
    setBusy(true); setErr(""); setLink("");
    try {
      const r = await call<{ token: string }>("POST", "/invitations", { email: email.trim(), role: "member", department_id: officeId });
      setLink(`${window.location.origin}/invite?token=${encodeURIComponent(r.token)}`);
      setCopied(false);
      setEmail("");
    } catch (e) { setErr(errorText(e, { fallbackKey: "deleg.err.invite" })); } finally { setBusy(false); }
  };
  const copy = async () => { try { await navigator.clipboard.writeText(link); setCopied(true); } catch { /* the link stays selectable */ } };
  return (
    <div data-testid="office-invite" className="grid gap-2 rounded-[10px] border border-line bg-panel p-3.5">
      <h3 className="text-[13px] font-semibold text-ink">{t("deleg.invite.panel")}</h3>
      <p className="text-[12.5px] text-mute">{t("deleg.invite.panelHint")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <input type="email" data-testid="office-invite-email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder={t("auth.email")} aria-label={t("auth.email")}
          className="min-w-0 flex-1 basis-56 rounded-[10px] border border-line bg-panel px-3 py-2 text-[13px] text-ink outline-none focus:border-accent" />
        <button type="button" data-testid="office-invite-send" disabled={busy || !email.includes("@")} onClick={send} className={`${btnPrimary} disabled:opacity-50`}>{t("members.invite.send")}</button>
      </div>
      {link && (
        <div data-testid="office-invite-link-box" className="grid gap-1">
          <p className="text-[11.5px] text-mute">{t("members.invite.linkOnce")}</p>
          <div className="flex gap-2">
            <input readOnly data-testid="office-invite-link" value={link} onFocus={(e) => e.currentTarget.select()} aria-label={t("deleg.invite.link")}
              className="min-w-0 flex-1 rounded-[10px] border border-line bg-panel px-3 py-2 text-[12.5px] text-ink" />
            <button type="button" onClick={copy} className={btnGhost}>{copied ? t("members.invite.copied") : t("members.invite.copy")}</button>
          </div>
        </div>
      )}
      {err && <p role="alert" data-testid="office-invite-error" className="text-[12.5px] font-semibold text-err">{err}</p>}
    </div>
  );
}
