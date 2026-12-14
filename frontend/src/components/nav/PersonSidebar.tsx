"use client";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Wordmark } from "../brand/Wordmark";
import { Icon, type IconName } from "../icons";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { useHome } from "@/lib/home";
import { logout, useSession } from "@/lib/session";
import { SWITCH_APP_URL, docsUrl, learningUrl, legalUrl } from "@/lib/config";
import { useMyFunctions } from "@/lib/useMyFunctions";
import { useCurrentOfficeStore } from "@/lib/currentOffice";
import { useNeedsYou } from "@/lib/needsYou";
import { useNeedsYouBadge } from "@/lib/useNeedsYouBadge";
import { chatsApi, type ConvRow } from "@/lib/chats";
import { NEW_CHAT_EVENT, SECTIONS, sectionOf } from "@/lib/navBridge";
import { convDisplayTitle } from "@/lib/chatsLogic";
import { departmentPath, groupConversations, navPlan } from "@/lib/navLogic";
import { useViewer } from "../connections/shared";

const MORE_KEY = "wf.sidebar.more";

function Row({ href, icon, label, testid, active, badge, onNavigate }: {
  href: string; icon: IconName; label: string; testid: string; active: boolean; badge?: number; onNavigate?: () => void;
}) {
  return (
    <Link href={href} prefetch={false} data-testid={testid} data-active={active} aria-current={active ? "page" : undefined} onClick={onNavigate}
      className={`flex min-h-9 items-center gap-2.5 rounded-[10px] px-2.5 py-1.5 text-[13px] font-medium transition-colors ${active ? "bg-accent-soft font-semibold text-accent" : "text-ink2 hover:bg-panel2 hover:text-ink"}`}>
      <Icon name={icon} size={17} className="shrink-0" />
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {badge ? <span data-testid={`${testid}-count`} className="rounded-full bg-accent px-1.5 text-[10.5px] font-semibold text-white">{badge > 99 ? "99+" : badge}</span> : null}
    </Link>
  );
}

/** Where a history row goes: a piece of work opens its panel in the chat, a conversation with one agent opens that agent. */
function hrefOf(r: ConvRow): string {
  if (r.request_id) return `/asistente?p=${encodeURIComponent(r.request_id)}`;
  if (r.agent_id) return `/asistente?a=${encodeURIComponent(r.agent_id)}`;
  return "/asistente";
}

function History({ onNavigate }: { onNavigate?: () => void }) {
  const { t } = useT();
  const pathname = usePathname() || "/";
  const [rows, setRows] = useState<ConvRow[] | null>(null);
  const [failed, setFailed] = useState(false);
  const requests = useStore((s) => Object.keys(s.requests).length);
  useEffect(() => {
    let live = true;
    chatsApi.conversations({ limit: 40 })
      .then((p) => { if (live) { setRows(p.items.filter((r) => !r.archived)); setFailed(false); } })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [pathname, requests]);
  const groups = useMemo(() => groupConversations(rows ?? [], new Date()), [rows]);
  return (
    <div data-testid="nav-history" className="min-h-0 flex-1 overflow-y-auto px-2.5 pb-2">
      {failed && !rows && <p role="status" className="px-2.5 py-2 text-[12px] text-mute">{t("nav.history.error")}</p>}
      {rows && rows.length === 0 && <p className="px-2.5 py-2 text-[12px] text-mute">{t("nav.history.none")}</p>}
      {groups.map((g) => (
        <section key={g.group} data-testid={`nav-history-${g.group}`} className="mt-2">
          <h2 className="px-2.5 pb-0.5 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-mute">{t(`nav.history.${g.group}`)}</h2>
          <ul className="space-y-0.5">
            {g.rows.map((r) => (
              <li key={r.id}>
                <Link href={hrefOf(r)} prefetch={false} onClick={onNavigate} data-testid="nav-history-item" title={convDisplayTitle(r, t)}
                  className="block truncate rounded-[10px] px-2.5 py-1.5 text-[12.5px] text-ink2 transition-colors hover:bg-panel2 hover:text-ink">{convDisplayTitle(r, t) || t("nav.newChat")}</Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function AccountFoot({ onNavigate }: { onNavigate?: () => void }) {
  const { t, locale } = useT();
  const router = useRouter();
  const user = useSession((s) => s.user);
  const offices = useCurrentOfficeStore((s) => s.offices);
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const down = (e: MouseEvent) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", down);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("mousedown", down); document.removeEventListener("keydown", key); };
  }, [open]);
  const name = user?.name || user?.email || "";
  const initials = name.split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join("");
  const path = departmentPath(offices, t("nav.company"));
  return (
    <div ref={wrap} className="relative shrink-0 border-t border-line p-2.5">
      {open && (
        <div role="menu" data-testid="nav-account-menu" className="absolute inset-x-2.5 bottom-[calc(100%-4px)] z-10 rounded-[10px] border border-line bg-panel p-1 shadow-float">
          <button type="button" role="menuitem" data-testid="nav-settings" onClick={() => { setOpen(false); onNavigate?.(); router.push("/settings"); }}
            className="flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[12.5px] font-medium text-ink hover:bg-panel2"><Icon name="settings" size={15} className="text-mute" />{t("nav.settings")}</button>
          {docsUrl(locale) && <button type="button" role="menuitem" data-testid="nav-docs" onClick={() => { setOpen(false); window.open(docsUrl(locale), "_blank", "noopener,noreferrer"); }}
            className="flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[12.5px] font-medium text-ink hover:bg-panel2"><Icon name="external" size={15} className="text-mute" />{t("nav.docs")}</button>}
          {learningUrl(locale) && <button type="button" role="menuitem" data-testid="nav-learning" onClick={() => { setOpen(false); window.open(learningUrl(locale), "_blank", "noopener,noreferrer"); }}
            className="flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[12.5px] font-medium text-ink hover:bg-panel2"><Icon name="external" size={15} className="text-mute" />{t("nav.learning")}</button>}
          {legalUrl(locale, "terms") && <button type="button" role="menuitem" data-testid="nav-legal" onClick={() => { setOpen(false); window.open(legalUrl(locale, "terms"), "_blank", "noopener,noreferrer"); }}
            className="flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[12.5px] font-medium text-ink hover:bg-panel2"><Icon name="external" size={15} className="text-mute" />{t("legal.page.terms")}</button>}
          {legalUrl(locale, "privacy") && <button type="button" role="menuitem" data-testid="nav-privacy" onClick={() => { setOpen(false); window.open(legalUrl(locale, "privacy"), "_blank", "noopener,noreferrer"); }}
            className="flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[12.5px] font-medium text-ink hover:bg-panel2"><Icon name="external" size={15} className="text-mute" />{t("legal.page.privacy")}</button>}
          {SWITCH_APP_URL && <button type="button" role="menuitem" data-testid="nav-switch-app" onClick={() => { setOpen(false); window.open(SWITCH_APP_URL, "_blank", "noopener,noreferrer"); }}
            className="flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[12.5px] font-medium text-ink hover:bg-panel2"><Icon name="external" size={15} className="text-mute" />{t("nav.switchApp")}</button>}
          <button type="button" role="menuitem" data-testid="nav-logout" onClick={() => { setOpen(false); void logout().then(() => { window.location.href = "/login"; }); }}
            className="flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[12.5px] font-medium text-err hover:bg-err/10"><Icon name="power" size={15} />{t("auth.logout")}</button>
        </div>
      )}
      <button type="button" data-testid="nav-account" aria-haspopup="menu" aria-expanded={open} aria-label={t("nav.account.menu")} onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2.5 rounded-[10px] px-2 py-1.5 text-left transition-colors hover:bg-panel2">
        <span aria-hidden className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-accent text-[11.5px] font-semibold text-white">{initials || "·"}</span>
        <span className="min-w-0 flex-1">
          <span data-testid="nav-account-name" className="block truncate text-[13px] font-semibold text-ink">{name}</span>
          <span data-testid="nav-account-dept" className="block truncate text-[11.5px] text-mute">{path}</span>
        </span>
        <Icon name="down" size={14} className={`shrink-0 text-mute transition-transform ${open ? "" : "rotate-180"}`} />
      </button>
    </div>
  );
}

/**
 * The one sidebar of the app (owner redesign 2026-12-13): the same frame for an employee, a department leader and
 * direction; it only grows with the profile (see lib/navLogic.ts). The server still decides every route.
 */
export function PersonSidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { t } = useT();
  const router = useRouter();
  const pathname = usePathname() || "/";
  const section = sectionOf(pathname);
  useNeedsYouBadge(); // keeps the count of "Te necesitan" fresh
  const pending = useNeedsYou((s) => s.count);
  const level = useHome((h) => h.home?.level);
  const preferFull = useHome((h) => h.preferFull);
  const offices = useCurrentOfficeStore((s) => s.offices);
  const held = useMyFunctions();
  const { isAdmin } = useViewer();
  useEffect(() => { void useHome.getState().load(); }, []);
  const leadsOffice = !!offices?.some((o) => o.is_lead && !o.general);
  const plan = navPlan({ level, leadsOffice, held, isAdmin, preferFull, pending });
  const [moreOpen, setMoreOpen] = useState(false);
  useEffect(() => { try { setMoreOpen(localStorage.getItem(MORE_KEY) === "1"); } catch { /* private mode */ } }, []);
  const toggleMore = () => setMoreOpen((o) => { try { localStorage.setItem(MORE_KEY, o ? "0" : "1"); } catch { /* ignore */ } return !o; });
  const moreItems = plan.more.map((id) => SECTIONS.find((s) => s.id === id)).filter((s): s is NonNullable<typeof s> => !!s);
  const moreActive = moreItems.some((s) => s.id === section || (s.id === "office" && section === "dashboard"));

  const newChat = () => {
    onNavigate?.();
    if (section === "assistant") window.dispatchEvent(new Event(NEW_CHAT_EVENT));
    else router.push("/asistente?new=1");
  };
  const link = (key: string, href: string, icon: IconName, label: string, active: boolean, badge?: number): ReactNode => (
    <Row key={key} href={href} icon={icon} label={label} testid={`nav-${key}`} active={active} badge={badge} onNavigate={onNavigate} />
  );

  return (
    <nav aria-label={t("nav.main")} data-testid="sidebar" className="wf-nav flex h-full flex-col border-r border-line bg-panel text-ink">
      <div className="flex h-14 shrink-0 items-center gap-2.5 px-4">
        <Wordmark variant="lockup" size={26} className="shrink-0" aria-label={t("brand.name")} />
        <span className="truncate text-[14px] font-semibold tracking-tight">{t("brand.product")}</span>
      </div>
      <div className="shrink-0 space-y-0.5 px-2.5 pb-2">
        <button type="button" data-testid="nav-new-chat" onClick={newChat}
          className="mb-1.5 flex min-h-10 w-full items-center justify-center gap-1.5 rounded-[10px] bg-accent px-3 py-2 text-[13px] font-semibold text-white transition-colors hover:bg-accent-hover">
          <Icon name="plus" size={15} />{t("nav.newChat")}
        </button>
        {plan.needsYou && link("pending", "/needs-you", "bell", t("nav.needsYou"), section === "pending", pending)}
        {plan.myFiles && link("drive", "/files", "folder", t("simple.files"), section === "drive")}
        {plan.department && link("mydept", "/departamento", "users", t("nav.myDept"), section === "mydept")}
        {plan.company && link("company", "/empresa", "office", t("nav.company"), section === "company")}
        {moreItems.length > 0 && (
          <div data-testid="nav-more">
            <button type="button" data-testid="nav-more-toggle" aria-expanded={moreOpen || moreActive} onClick={toggleMore}
              className="flex min-h-9 w-full items-center gap-2.5 rounded-[10px] px-2.5 py-1.5 text-[13px] font-medium text-ink2 transition-colors hover:bg-panel2 hover:text-ink">
              <Icon name="chevron" size={15} className={`shrink-0 transition-transform duration-150 ${moreOpen || moreActive ? "rotate-90" : ""}`} />
              <span className="min-w-0 flex-1 truncate text-left">{t("nav.moreTools")}</span>
            </button>
            {(moreOpen || moreActive) && (
              <div className="ml-3 space-y-0.5 border-l border-line pl-1.5">
                {moreItems.map((s) => link(s.id, s.href, s.icon, t(s.label), s.id === section || (s.id === "office" && section === "dashboard")))}
              </div>
            )}
          </div>
        )}
      </div>
      <History onNavigate={onNavigate} />
      <AccountFoot onNavigate={onNavigate} />
    </nav>
  );
}
