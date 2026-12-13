"use client";
import { useEffect, useState, type FormEvent } from "react";
import { useT } from "@/lib/i18n";
import { identityApi, type IdentityRole, type SamlView } from "@/lib/identityApi";
import { Btn } from "../ui";
import { ErrorLine, inputCls } from "../connections/shared";
import { CopyField, IdCard, IdCheck, idErrorKey } from "./identityShared";

const ROLES: IdentityRole[] = ["member", "viewer", "admin"];

/** SAML 2.0 single sign-on (Entra ID, Okta, ADFS, Ping...) next to OpenID Connect. Only signed assertions are accepted. */
export function IdentitySaml({ onChanged }: { onChanged: () => void }) {
  const { t } = useT();
  const [view, setView] = useState<SamlView | null>(null);
  const [xml, setXml] = useState("");
  const [mcert, setMcert] = useState("");
  const [url, setUrl] = useState("");
  const [attrs, setAttrs] = useState({ email: "", name: "", department: "", manager: "" });
  const [role, setRole] = useState<IdentityRole>("member");
  const [enabled, setEnabled] = useState(true);
  const [jit, setJit] = useState(false);
  const [idp, setIdp] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = (v: SamlView) => {
    setView(v); setUrl(v.metadata_url); setXml(""); setRole(v.default_role || "member"); setEnabled(v.configured ? v.enabled : true);
    setJit(v.jit); setIdp(v.allow_idp_initiated);
    setAttrs({ email: v.email_attr, name: v.name_attr, department: v.department_attr, manager: v.manager_attr });
  };
  useEffect(() => { identityApi.saml().then(load).catch((x) => setErr(t(idErrorKey(x)))); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, []);

  const run = async (fn: () => Promise<void>) => { setBusy(true); setErr(null); setNote(null); try { await fn(); } catch (x) { setErr(t(idErrorKey(x))); } setBusy(false); };
  const save = (e: FormEvent) => { e.preventDefault(); return run(async () => {
    load(await identityApi.saveSaml({ enabled, metadata_xml: xml.trim(), metadata_url: url.trim(), metadata_cert: mcert.trim(), email_attr: attrs.email.trim(), name_attr: attrs.name.trim(),
      department_attr: attrs.department.trim(), manager_attr: attrs.manager.trim(), default_role: role, jit, allow_idp_initiated: idp }));
    setNote(t("idn.saved")); onChanged();
  }); };
  const rotateKey = () => { if (!window.confirm(t("idn.saml.rotateConfirm"))) return; return run(async () => { load(await identityApi.rotateSamlKey()); setNote(t("idn.saml.rotated")); }); };
  const refresh = () => run(async () => { load(await identityApi.refreshSaml()); setNote(t("idn.saml.refreshed")); });
  const remove = () => { if (!window.confirm(t("idn.saml.removeConfirm"))) return; return run(async () => { await identityApi.removeSaml(); load(await identityApi.saml()); onChanged(); }); };
  const attr = (k: keyof typeof attrs, label: string) => (
    <label className="block text-xs font-medium text-ink2"><span className="mb-1 block">{label}</span>
      <input data-testid={`idn-saml-attr-${k}`} spellCheck={false} className={inputCls} value={attrs[k]} onChange={(e) => setAttrs((a) => ({ ...a, [k]: e.target.value }))} />
    </label>
  );

  return (
    <IdCard testid="idn-saml" title={t("idn.saml.title")} desc={t("idn.saml.body")}>
      {view && (
        <div className="space-y-2">
          <CopyField testid="idn-saml-entity" label={t("idn.saml.entity")} value={view.sp.entity_id} />
          <CopyField testid="idn-saml-acs" label={t("idn.saml.acs")} value={view.sp.acs_url} />
          <CopyField testid="idn-saml-spmeta" label={t("idn.saml.spMeta")} value={view.sp.metadata_url} />
        </div>
      )}
      {view?.configured && (
        <p className="text-[12.5px] text-ink2" data-testid="idn-saml-status">
          {t("idn.saml.status", { idp: view.idp_entity_id, certs: view.cert_count })}
          {view.cert_expires_at ? ` ${t("idn.saml.expires", { when: new Date(view.cert_expires_at).toLocaleDateString() })}` : ""}
        </p>
      )}
      {view?.configured && (
        <p className="text-[12.5px] text-ink2" data-testid="idn-saml-signed">
          {view.metadata_signed ? t(view.metadata_pinned ? "idn.saml.signedPinned" : "idn.saml.signed") : t("idn.saml.unsigned")}
        </p>
      )}
      {view?.encryption_ready && (
        <div className="space-y-2" data-testid="idn-saml-enc">
          <CopyField testid="idn-saml-enccert" label={t("idn.saml.encCert")} value={view.encryption_cert ?? ""} />
          <p className="text-[11.5px] text-mute">{t("idn.saml.encHelp")}</p>
          <Btn onClick={rotateKey} disabled={busy} data-testid="idn-saml-rotate">{t("idn.saml.rotate")}</Btn>
        </div>
      )}
      <form onSubmit={save} className="space-y-3">
        <label className="block text-xs font-medium text-ink2"><span className="mb-1 block">{t("idn.saml.metaUrl")}</span>
          <input data-testid="idn-saml-url" inputMode="url" spellCheck={false} placeholder="https://" className={inputCls} value={url} onChange={(e) => setUrl(e.target.value)} />
        </label>
        <label className="block text-xs font-medium text-ink2"><span className="mb-1 block">{t("idn.saml.metaXml")}</span>
          <textarea data-testid="idn-saml-xml" rows={4} spellCheck={false} className={`${inputCls} font-mono`} value={xml} onChange={(e) => setXml(e.target.value)}
            placeholder={view?.configured ? t("idn.saml.metaKept") : ""} />
        </label>
        <label className="block text-xs font-medium text-ink2"><span className="mb-1 block">{t("idn.saml.metaCert")}</span>
          <textarea data-testid="idn-saml-metacert" rows={3} spellCheck={false} className={`${inputCls} font-mono`} value={mcert} onChange={(e) => setMcert(e.target.value)}
            placeholder={view?.metadata_pinned ? t("idn.saml.metaKept") : "-----BEGIN CERTIFICATE-----"} />
          <span className="mt-1 block text-[11.5px] text-mute">{t("idn.saml.metaCertHelp")}</span>
        </label>
        <p className="text-[11.5px] text-mute">{t("idn.saml.attrsHelp")}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          {attr("email", t("idn.saml.attrEmail"))}{attr("name", t("idn.saml.attrName"))}
          {attr("department", t("idn.saml.attrDepartment"))}{attr("manager", t("idn.saml.attrManager"))}
        </div>
        <label className="block text-xs font-medium text-ink2"><span className="mb-1 block">{t("idn.sso.role")}</span>
          <select data-testid="idn-saml-role" className={inputCls} value={role} onChange={(e) => setRole(e.target.value as IdentityRole)}>
            {ROLES.map((r) => <option key={r} value={r}>{t(`members.roles.${r}`)}</option>)}
          </select>
        </label>
        <IdCheck testid="idn-saml-enabled" label={t("idn.saml.enabled")} checked={enabled} onChange={setEnabled} />
        <IdCheck testid="idn-saml-jit" label={t("idn.sso.jit")} hint={t("idn.sso.jitHint")} checked={jit} onChange={setJit} />
        <IdCheck testid="idn-saml-idp" label={t("idn.saml.idpInitiated")} hint={t("idn.saml.idpInitiatedHint")} checked={idp} onChange={setIdp} />
        <ErrorLine msg={err} />
        {note && <p role="status" className="text-xs font-medium text-ok">{note}</p>}
        <div className="flex flex-wrap gap-2">
          <Btn type="submit" kind="primary" disabled={busy || (!xml.trim() && !url.trim())} data-testid="idn-saml-save">{t("idn.save")}</Btn>
          {view?.configured && view.metadata_url && <Btn onClick={refresh} disabled={busy} data-testid="idn-saml-refresh">{t("idn.saml.refresh")}</Btn>}
          {view?.configured && <Btn kind="danger" onClick={remove} disabled={busy} data-testid="idn-saml-remove">{t("idn.saml.remove")}</Btn>}
        </div>
      </form>
    </IdCard>
  );
}
