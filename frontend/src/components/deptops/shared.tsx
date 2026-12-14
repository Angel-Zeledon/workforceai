"use client";
import { useT } from "@/lib/i18n";
import { hasKey } from "@/lib/i18n-core";
import { ApiError } from "@/lib/api";
import { errCodeKey } from "@/lib/deptopsLogic";
import { ErrorNote } from "../ui/ErrorNote";

/** A refusal of the server is a code: when the screen has a sentence for it, that is what is read; otherwise the usual note. */
export function DopsError({ err, onRetry }: { err: unknown; onRetry?: () => void }) {
  const { t } = useT();
  if (err == null) return null;
  const code = err instanceof ApiError ? err.code : undefined;
  const key = errCodeKey(code, hasKey);
  if (key) return <div role="alert" data-testid="dops-error" className="rounded-[10px] border border-err/25 bg-err/5 px-3 py-2 text-xs text-ink2">{t(key)}</div>;
  return <ErrorNote err={err} onRetry={onRetry} />;
}

/** The legal notes the Legal and RR. HH. screens carry: the product shows the company's own rules, not legal advice. */
export function AdviserNote() {
  const { t } = useT();
  return <p className="rounded-[10px] border border-line bg-panel2 px-3 py-2 text-[12px] text-ink2" data-testid="dops-adviser">{t("dops.adviser")}</p>;
}

export const sel = "min-h-9 rounded-[10px] border border-line bg-panel px-2 text-[13px]";
