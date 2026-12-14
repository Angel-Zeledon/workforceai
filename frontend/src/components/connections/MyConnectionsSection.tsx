"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { myConnectionsApi, returnState, type PersonalOffer } from "@/lib/myConnectionsApi";
import { Btn } from "../ui";
import { ErrorLine } from "./shared";

/** «Mis conexiones»: a person signs in with their own account to the connections the company set to take personal accounts,
 *  so the company's system answers with what that person may see. Shown only when there is something to connect.
 *  Texts: myconn.*. */
export function MyConnectionsSection() {
  const { t } = useT();
  const [offers, setOffers] = useState<PersonalOffer[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [back, setBack] = useState<ReturnType<typeof returnState>>(undefined);

  const load = useCallback(async () => {
    try { setOffers(await myConnectionsApi.list()); } catch { setOffers([]); }
  }, []);
  useEffect(() => { void load(); setBack(returnState(window.location.search)); }, [load]);

  const connect = async (id: string) => {
    setBusy(id); setErr(null);
    try {
      const url = await myConnectionsApi.start(id);
      if (url) window.location.assign(url);
    } catch { setErr(t("myconn.err.start")); } finally { setBusy(null); }
  };
  const disconnect = async (o: PersonalOffer) => {
    if (!window.confirm(t("myconn.disconnectConfirm", { name: o.label }))) return;
    setBusy(o.connection_id); setErr(null);
    try { setOffers(await myConnectionsApi.disconnect(o.connection_id)); } catch { setErr(t("myconn.err.off")); } finally { setBusy(null); }
  };

  if (!offers || offers.length === 0) return null;
  return (
    <div data-testid="myconn" className="space-y-2">
      <h2 className="text-sm font-semibold text-ink">{t("myconn.title")}</h2>
      <p className="text-xs text-mute">{t("myconn.help")}</p>
      {back && <p role="status" data-testid="myconn-back" className={`text-xs font-medium ${back === "connected" ? "text-ok" : "text-[#b4443c]"}`}>{t(`myconn.back.${back}`)}</p>}
      <ul className="space-y-2">
        {offers.map((o) => (
          <li key={o.connection_id} data-testid="myconn-row" data-connected={o.connected} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-panel px-3 py-2">
            <span className="min-w-0">
              <span className="block text-sm font-semibold text-ink">{o.label}</span>
              <span className="block text-[11.5px] text-mute">
                {o.connected ? t("myconn.connected") : o.required ? t("myconn.requiredHint") : t("myconn.optionalHint")}
              </span>
            </span>
            {o.connected
              ? <Btn data-testid="myconn-off" disabled={busy === o.connection_id} onClick={() => disconnect(o)}>{t("myconn.disconnect")}</Btn>
              : <Btn kind="primary" data-testid="myconn-on" disabled={busy === o.connection_id} onClick={() => connect(o.connection_id)}>{t("myconn.connect")}</Btn>}
          </li>
        ))}
      </ul>
      <ErrorLine msg={err} />
    </div>
  );
}
