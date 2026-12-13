"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { API_URL } from "@/lib/config";
import { channelsApi, type ChannelSecrets } from "@/lib/dataProtectionApi";
import { officesApi } from "@/lib/officesApi";
import { CHANNEL_KINDS, channelSnippet, parseOrigins, parseSenders, type Channel, type ChannelKind } from "@/lib/dataProtectionLogic";
import { btnDanger, btnGhost, btnPrimary, inputCls } from "../org/shared";

/**
 * Entry points of the company besides the employee chat: an API for its own systems, an e-mail address per department and a
 * chat widget for its intranet. Each one belongs to ONE department and to a sponsor (a person of the company who answers for
 * it), goes through the same routing, permissions, budgets and audit as the chat, and has a daily limit. The secret is shown once.
 * Contract: backend/internal/api/channels.go.
 */
export function ChannelsSettings() {
  const { t } = useT();
  const [list, setList] = useState<Channel[] | null>(null);
  const [info, setInfo] = useState({ inbound_domain: "", widget: false });
  const [offices, setOffices] = useState<{ id: string; name: string }[]>([]);
  const [kind, setKind] = useState<ChannelKind>("api");
  const [name, setName] = useState("");
  const [office, setOffice] = useState("");
  const [origins, setOrigins] = useState("");
  const [senders, setSenders] = useState("");
  const [limit, setLimit] = useState("500");
  const [fresh, setFresh] = useState<{ kind: ChannelKind; secrets: ChannelSecrets } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const base = typeof window !== "undefined" && API_URL.startsWith("/") ? `${window.location.origin}${API_URL}` : API_URL;

  const load = useCallback(() => {
    channelsApi.list().then((r) => { setList(r.channels); setInfo({ inbound_domain: r.inbound_domain, widget: r.widget }); setError(null); }).catch((e) => setError(errorText(e, { fallbackKey: "chn.err.load" })));
    officesApi.list().then((r) => setOffices((r.offices ?? []).map((o) => ({ id: o.id, name: o.name })))).catch(() => setOffices([]));
  }, []);
  useEffect(load, [load]);

  const create = async () => {
    setBusy(true); setError(null); setFresh(null);
    try {
      const o = parseOrigins(origins);
      if (kind === "widget" && (o.bad || o.ok.length === 0)) throw { local: "origins" };
      const s = parseSenders(senders);
      if (kind === "email" && s.bad) throw { local: "senders" };
      const r = await channelsApi.create({ kind, name: name.trim(), office_id: office || undefined, allowed_origins: kind === "widget" ? o.ok : undefined, allowed_senders: kind === "email" ? s.ok : undefined, daily_limit: Number(limit) || undefined });
      setFresh({ kind, secrets: r.secrets }); setName(""); setOrigins(""); setSenders(""); load();
    } catch (e) {
      const local = (e as { local?: string })?.local;
      setError(local === "origins" || local === "senders" ? t(`chn.err.${local}`) : errorText(e, { fallbackKey: "chn.err.save" }));
    } finally { setBusy(false); }
  };
  const revoke = async (c: Channel) => {
    if (!window.confirm(t("chn.revoke.confirm", { name: c.name }))) return;
    try { await channelsApi.revoke(c.id); load(); } catch (e) { setError(errorText(e, { fallbackKey: "chn.err.save" })); }
  };
  const officeName = (id: string) => offices.find((o) => o.id === id)?.name ?? id;

  return (
    <div className="mx-auto grid max-w-3xl gap-4 p-4 sm:p-6" data-testid="channels">
      <p className="text-[13px] leading-snug text-mute">{t("chn.intro")}</p>

      <fieldset className="grid gap-2 rounded-lg border border-line px-3 py-3" data-testid="chn-new">
        <legend className="px-1 text-[13px] font-semibold text-ink">{t("chn.new.title")}</legend>
        <div className="flex flex-wrap gap-2">
          {CHANNEL_KINDS.map((k) => (
            <label key={k} className={`flex items-center gap-1.5 rounded-lg border px-3 py-2 text-[13px] ${kind === k ? "border-[#0A66C2] bg-panel2/60" : "border-line"} ${k === "widget" && !info.widget || k === "email" && !info.inbound_domain ? "opacity-50" : "cursor-pointer"}`}>
              <input type="radio" name="chn-kind" checked={kind === k} disabled={(k === "widget" && !info.widget) || (k === "email" && !info.inbound_domain)} onChange={() => setKind(k)} />{t(`chn.kind.${k}`)}
            </label>
          ))}
        </div>
        <p className="text-[12px] text-mute">{t(`chn.kind.${kind}.help`)}</p>
        <input className={inputCls} aria-label={t("chn.name")} placeholder={t("chn.name")} value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />
        <label className="grid gap-1 text-[12.5px] text-ink2">{t("chn.office")}
          <select className={inputCls} value={office} onChange={(e) => setOffice(e.target.value)}>
            <option value="">{t("chn.office.general")}</option>
            {offices.filter((o) => o.id !== "general").map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
        </label>
        {kind === "widget" && <label className="grid gap-1 text-[12.5px] text-ink2">{t("chn.origins")}<textarea className={inputCls} rows={2} placeholder="https://intranet.empresa.com" value={origins} onChange={(e) => setOrigins(e.target.value)} /><span className="text-[11.5px] text-mute">{t("chn.origins.help")}</span></label>}
        {kind === "email" && <label className="grid gap-1 text-[12.5px] text-ink2">{t("chn.senders")}<textarea className={inputCls} rows={2} placeholder="@empresa.com" value={senders} onChange={(e) => setSenders(e.target.value)} /><span className="text-[11.5px] text-mute">{t("chn.senders.help")}</span></label>}
        <label className="grid gap-1 text-[12.5px] text-ink2">{t("chn.limit")}<input className={`${inputCls} max-w-[140px]`} type="number" min={1} max={100000} value={limit} onChange={(e) => setLimit(e.target.value)} /></label>
        <div><button type="button" data-testid="chn-create" className={btnPrimary} disabled={busy || !name.trim()} onClick={() => void create()}>{t("chn.create")}</button></div>
        <p className="text-[11.5px] text-mute">{t("chn.sponsor")}</p>
      </fieldset>

      {fresh && (
        <div role="status" className="grid gap-2 rounded-lg border border-[#0A66C2] bg-panel2/60 p-3" data-testid="chn-secret">
          <b className="text-[13px] text-ink">{t("chn.secret.title")}</b>
          <p className="text-[12.5px] text-mute">{t("chn.secret.once")}</p>
          {fresh.secrets.address && <div className="text-[13px]"><span className="text-mute">{t("chn.secret.address")}: </span><code className="break-all font-mono">{fresh.secrets.address}</code></div>}
          <pre className="overflow-x-auto whitespace-pre-wrap break-all rounded-md bg-white p-2 font-mono text-[12px]">{channelSnippet(fresh.kind, base, fresh.secrets.token)}</pre>
          {fresh.kind === "email" && <p className="text-[12px] text-mute">{t("chn.secret.emailHelp")}</p>}
          <div><button type="button" className={btnGhost} onClick={() => setFresh(null)}>{t("chn.secret.done")}</button></div>
        </div>
      )}

      <div className="grid gap-2" data-testid="chn-list">
        {list?.length === 0 && <p className="text-[12.5px] text-mute">{t("chn.empty")}</p>}
        {list?.map((c) => (
          <div key={c.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-line px-3 py-2 text-[13px]" data-testid={`chn-row-${c.id}`}>
            <span className="font-semibold text-ink">{c.name}</span>
            <span className="text-mute">{t(`chn.kind.${c.kind}`)} · {c.office_id ? officeName(c.office_id) : t("chn.office.general")}</span>
            {c.revoked_at ? <span className="ml-auto text-[12px] text-mute">{t("chn.revoked")}</span> : (
              <>
                <span className="text-[12px] text-mute">{c.last_used_at ? t("chn.lastUsed", { when: fmtDateTime(c.last_used_at) }) : t("chn.neverUsed")}</span>
                <button type="button" className={`${btnDanger} ml-auto`} onClick={() => void revoke(c)}>{t("chn.revoke")}</button>
              </>
            )}
          </div>
        ))}
      </div>
      {error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
    </div>
  );
}
