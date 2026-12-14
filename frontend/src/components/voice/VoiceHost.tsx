"use client";
import { useEffect } from "react";
import { usePathname } from "next/navigation";
import { useT } from "@/lib/i18n";
import { useVoiceMode } from "@/lib/voiceMode";
import { AssistHost } from "./AssistHost";
import { VoiceMode } from "./VoiceMode";

const MicIcon = ({ size = 18 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
  </svg>
);

/** The voice button inside the message box (desktop): opens the full-screen voice mode. Shown only when the company allows voice. */
export function VoiceModeButton() {
  const { t } = useT();
  const info = useVoiceMode((s) => s.info);
  const setOpen = useVoiceMode((s) => s.setOpen);
  if (!info?.enabled) return null;
  return (
    <button type="button" onClick={() => setOpen(true)} aria-label={t("vm.open")} title={t("vm.open")} data-testid="voice-mode-open"
      className="hidden h-9 w-9 shrink-0 items-center justify-center rounded-full text-accent transition hover:bg-accent-soft md:inline-flex"><MicIcon /></button>
  );
}

/** Mounted once in the shell: loads what the company allows, shows the prominent mobile button, the voice mode itself and the
 *  assistant's trail / confirmation / preview bar. */
export function VoiceHost() {
  const { t } = useT();
  const path = usePathname();
  const info = useVoiceMode((s) => s.info);
  const open = useVoiceMode((s) => s.open);
  const setOpen = useVoiceMode((s) => s.setOpen);
  const load = useVoiceMode((s) => s.load);
  useEffect(() => { void load(); }, [load]);
  const onChat = path === "/asistente";
  return (
    <>
      {info?.enabled && !open && (
        <button type="button" onClick={() => setOpen(true)} aria-label={t("vm.open")} title={t("vm.open")} data-testid="voice-fab"
          className={`fixed right-4 z-[60] inline-flex h-14 w-14 items-center justify-center rounded-full bg-accent text-white shadow-float transition hover:bg-accent-hover md:hidden ${onChat ? "bottom-[calc(env(safe-area-inset-bottom)+84px)]" : "bottom-[calc(env(safe-area-inset-bottom)+20px)]"}`}>
          <MicIcon size={24} />
        </button>
      )}
      <VoiceMode />
      <AssistHost />
    </>
  );
}
