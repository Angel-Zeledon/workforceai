import { AgentMark } from "../brand/AgentMark";
import { useT } from "@/lib/i18n";

/** Wordmark: the agent mark (same drawing as the app icon) + the product name. */
export function Brand({ tone = "dark", className = "" }: { tone?: "dark" | "light"; className?: string }) {
  const { t } = useT();
  const text = tone === "light" ? "text-white" : "text-ink";
  return (
    <span className={`inline-flex items-center gap-2.5 ${className}`}>
      <AgentMark size={28} tone={tone} />
      <span className={`text-[15px] font-semibold tracking-tight ${text}`}>{t("brand.name")}</span>
    </span>
  );
}
