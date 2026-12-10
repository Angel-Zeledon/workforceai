"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { chatPrivacyApi } from "@/lib/chatPrivacyApi";
import { noticeKeys, viaKey, type ChatNotice } from "@/lib/chatPrivacyLogic";

/**
 * What can be read of the employee's chats with the agents, and by whom: one line above the chat box that opens into the
 * full notice (the leader of the department never reads them; whether Cumplimiento can depends on the rule of their country
 * and its legal basis; every read is listed when the rule shows it). Server: GET /me/chat-privacy. Nothing is shown when it
 * cannot be read (the server decides, this only presents it).
 */
export function ChatPrivacyNotice() {
  const { t, locale } = useT();
  const [n, setN] = useState<ChatNotice | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => { chatPrivacyApi.mine().then(setN).catch(() => setN(null)); }, []);
  if (!n) return null;
  const keys = noticeKeys(n);
  return (
    <div data-testid="chat-privacy" className="mb-1.5 text-[11.5px] text-mute">
      <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} data-testid="chat-privacy-toggle" className="underline-offset-2 hover:underline focus-visible:underline">
        {t(n.readable ? "chatpriv.line.readable" : "chatpriv.line.none")}
      </button>
      {open && (
        <div role="note" data-testid="chat-privacy-detail" className="mt-1 space-y-1 rounded-[10px] border border-line bg-panel p-2.5 leading-relaxed text-ink2">
          {keys.map((k) => <p key={k}>{t(k)}</p>)}
          {n.readable && n.legal_basis && <p data-testid="chat-privacy-basis">{t("chatpriv.basis", { basis: n.legal_basis })}</p>}
          {n.reads_shown && (
            n.reads.length === 0
              ? <p data-testid="chat-privacy-noreads">{t("chatpriv.reads.none")}</p>
              : (
                <ul data-testid="chat-privacy-reads" className="list-disc pl-4">
                  {n.reads.map((r) => <li key={r.id}>{t("chatpriv.reads.item", { when: new Date(r.at).toLocaleString(locale), via: t(viaKey(r.via)), basis: r.basis })}</li>)}
                </ul>
              )
          )}
        </div>
      )}
    </div>
  );
}
