import { Wordmark } from "../brand/Wordmark";
import { useT } from "@/lib/i18n";

/** The mymlflow wordmark (lockup, as on mymlflow.com) with the product name next to it («Oficinas» / «Office» / «Escritórios»). */
export function Brand({ tone = "dark", className = "" }: { tone?: "dark" | "light"; className?: string }) {
  const { t } = useT();
  const text = tone === "light" ? "text-white" : "text-ink";
  return (
    <span className={`inline-flex items-center gap-2.5 ${className}`}>
      <Wordmark variant="lockup" size={26} />
      <span className={`text-[15px] font-semibold tracking-tight ${text}`}>{t("brand.product")}</span>
    </span>
  );
}
