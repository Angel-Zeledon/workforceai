"use client";
import { useEffect, type ReactNode, type RefObject } from "react";
import { useT, trOr, tr } from "@/lib/i18n";
import { hasKey } from "@/lib/i18n-core";
import { errorText } from "@/lib/errors";
import { errCode } from "@/lib/connections/api";
import { useConnections } from "@/lib/connections/store";
import type { ConnStatus, Human, Risk } from "@/lib/connections/types";
import { usePageMode } from "../nav/pageMode";
import { classHelpKey, classLabelKey, classTone, readClass } from "@/lib/riskLogic";

/** Translates an error thrown by the API layer into a localized, provider-agnostic message. */
export function errText(e: unknown): string {
  const code = errCode(e), key = `conn.err.${code}`;
  return code !== "request_failed" && hasKey(key) ? tr(key) : errorText(e);
}

/** Current (mock or real) viewer; permissions follow the table in section 10 of the spec. */
export function useViewer() {
  const controls = useConnections((s) => s.controls);
  const viewer: Human | null = controls?.viewer ?? null;
  const role = viewer?.role ?? "member";
  return {
    viewer,
    isOwner: role === "owner",
    isAdmin: role === "owner" || role === "admin",
  };
}

const STATUS_COLOR: Record<ConnStatus, string> = {
  pending: "#5b6678", active: "#2f7d55", needs_reauth: "#a86208", error: "#b4443c", suspended: "#a86208", revoked: "#5b6678", expired: "#a86208",
};
export function StatusBadge({ status, testId = "conn-status" }: { status: ConnStatus; testId?: string }) {
  const { t } = useT();
  const c = STATUS_COLOR[status] ?? "#5b6678";
  return (
    <span data-testid={testId} data-status={status} className="inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-[2px] text-[10px] font-semibold uppercase tracking-wide" style={{ background: `${c}1a`, color: c }}>
      <span className="h-1.5 w-1.5 rounded-full" style={{ background: c }} />
      {t(`conn.status.${status}`)}
    </span>
  );
}

const RISK_COLOR: Record<Risk, string> = { low: "#2f7d55", medium: "#a86208", high: "#b4443c" };
export function CapChip({ cap, risk, dim, cls }: { cap: string; risk: Risk; dim?: boolean; cls?: string }) {
  const { t } = useT();
  const c = RISK_COLOR[risk];
  return (
    <span className={`inline-flex items-center whitespace-nowrap rounded-md border px-2 py-[1px] text-[10px] font-semibold ${dim ? "opacity-50" : ""}`} style={{ borderColor: `${c}66`, background: `${c}18`, color: c }}>
      {t(`conn.capShort.${cap}`)}
      {cls && <span data-testid={`risk-class-${cls}`} title={t(classHelpKey(readClass(cls)))} className="ml-1.5 border-l pl-1.5 text-[9.5px] uppercase tracking-wide" style={{ borderColor: `${classTone(readClass(cls))}66`, color: classTone(readClass(cls)) }}>{t(classLabelKey(readClass(cls)))}</span>}
    </span>
  );
}

export function Modal({ children, onClose, testId, wide }: { children: ReactNode; onClose: () => void; testId?: string; wide?: boolean }) {
  const page = usePageMode();
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  if (page) return <div data-testid={testId} role="region" className={`mx-auto w-full px-5 py-5 ${wide ? "max-w-2xl" : "max-w-md"}`}>{children}</div>;
  return (
    <div className="fixed inset-0 z-[80] flex items-end justify-center bg-ink/35 p-0 sm:items-center sm:p-4" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div data-testid={testId} role="dialog" aria-modal="true" className={`ac-pop max-h-[92dvh] w-full overflow-y-auto overflow-x-hidden rounded-t-2xl border border-line bg-panel px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-4 shadow-float sm:max-h-[90dvh] sm:rounded-xl sm:p-5 ${wide ? "max-w-2xl" : "max-w-md"}`}>
        {children}
      </div>
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block">
      <span className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-mute">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-mute">{hint}</span>}
    </label>
  );
}
export const inputCls = "w-full rounded-md border border-line-strong bg-panel px-3 py-1.5 text-sm text-ink outline-none transition placeholder:text-mute/70 focus:border-accent disabled:bg-panel2 disabled:opacity-60";

/** Optional new secret sent with an edit (uncontrolled: read from the DOM at save time and cleared right away).
 *  Without the admin permissions it is required to change where the secret goes (credential_required). */
export function EditSecretField({ inputRef }: { inputRef: RefObject<HTMLInputElement | null> }) {
  const { t } = useT();
  return (
    <Field label={t("conn.edit.newSecret")} hint={t("conn.edit.newSecretHint")}>
      <input ref={inputRef} data-testid="conn-edit-secret" data-sensitive type="password" autoComplete="new-password" data-1p-ignore data-lpignore="true" className={inputCls} />
    </Field>
  );
}

/** Reads and wipes an EditSecretField: the secret leaves the DOM before the request is sent. */
export function takeSecret(ref: RefObject<HTMLInputElement | null>): string | undefined {
  const v = ref.current?.value ?? "";
  if (ref.current) ref.current.value = "";
  return v || undefined;
}

export function ErrorLine({ msg }: { msg: string | null }) {
  if (!msg) return null;
  return <div role="alert" data-testid="conn-error" className="rounded-md border border-err/30 bg-err/5 px-3 py-1.5 text-xs font-medium text-err">{msg}</div>;
}
