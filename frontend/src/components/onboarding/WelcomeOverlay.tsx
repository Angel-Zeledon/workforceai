"use client";
import { useEffect, useRef, useState } from "react";
import { fmtNumber, useT } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { usePreferences } from "@/lib/preferences";
import { useOfficeView } from "@/lib/officeView";
import { useRewards } from "@/lib/rewards";
import { Wordmark } from "../brand/Wordmark";
import { CoinIcon } from "../shop/Coin";
import { Icon } from "../icons";
import { useTour } from "../tour/store";
import { welcomePlan, type Welcome } from "@/lib/teamsLogic";
import { teamsApi } from "@/lib/teamsApi";
import { TeamWelcomeBody } from "./TeamWelcome";
import { TeamSetupWizard } from "./TeamSetupWizard";

/** One welcome per account (per browser when auth is off): what this office is, the starter coins, and where to begin. */
const seenKey = (uid: string) => `wf.welcome.v1.${uid}`;
const COINS = 14; // falling coins in the animation
export const welcomeSeen = (uid: string) => { try { return localStorage.getItem(seenKey(uid)) === "1"; } catch { return false; } };
const read = (k: string) => { try { return localStorage.getItem(k) === "1"; } catch { return false; } };
const write = (k: string) => { try { localStorage.setItem(k, "1"); } catch { /* storage unavailable: it will show again */ } };

/** Once the welcome has opened in this browser session it does not open again (not after closing it, nor after leaving the office without touching it). */
const SESSION_KEY = "wf.welcome.session";
const openedThisSession = () => { try { return sessionStorage.getItem(SESSION_KEY) === "1"; } catch { return false; } };
const markOpened = () => { try { sessionStorage.setItem(SESSION_KEY, "1"); } catch { /* no session storage: the in-memory flag covers it */ } sessionFlag = true; };
let sessionFlag = false;

export function WelcomeOverlay() {
  const { t } = useT();
  const status = useSession((s) => s.status);
  const user = useSession((s) => s.user);
  const reduce = usePreferences((s) => s.prefs.reduceMotion);
  const office3d = usePreferences((s) => s.prefs.office3d);
  const { view } = useOfficeView();
  // the coins are spent in the shop, which only exists with the animated office: without it the welcome does not show them
  const wallet = useRewards((s) => s.wallet.balance);
  const balance = office3d ? wallet : 0;
  const [open, setOpen] = useState(false);
  const [shown, setShown] = useState(0);
  // E1: the welcome of this person's case (solo, responsible, team member); null = the classic welcome.
  const [team, setTeam] = useState<Welcome | null>(null);
  const [setup, setSetup] = useState<Welcome | null>(null);
  const plan = welcomePlan(team);
  const card = useRef<HTMLDivElement>(null);
  const key = seenKey(user?.id ?? "anon");
  const noMotion = reduce || (typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);

  // Open once, after the scene has had a moment to appear. Needs a settled session (signed in, or auth turned off).
  useEffect(() => {
    if (status !== "authenticated" && status !== "disabled") return;
    if (read(key) || sessionFlag || openedThisSession()) return;
    void useRewards.getState().load();
    let alive = true;
    void teamsApi.welcome().then((w) => { if (alive) setTeam(w); });
    const id = setTimeout(() => { markOpened(); setOpen(true); }, 900);
    return () => { alive = false; clearTimeout(id); };
  }, [status, key]);

  // Count the starter coins up, unless motion is reduced.
  useEffect(() => {
    if (!open) return;
    if (noMotion || balance <= 0) { setShown(balance); return; }
    let raf = 0;
    const t0 = performance.now();
    const step = (now: number) => {
      const p = Math.min(1, (now - t0) / 1100);
      setShown(Math.round(balance * (1 - Math.pow(1 - p, 3))));
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [open, balance, noMotion]);

  const close = (tour: boolean) => {
    write(key);
    setOpen(false);
    if (tour) setTimeout(() => useTour.getState().start(view === "3d" ? "office-v1" : "dashboard-v1"), 250);
  };
  // The responsible's main button opens the team set-up instead of closing into the office.
  const primary = () => {
    if (plan?.primary === "setup" && team) { setSetup(team); close(false); return; }
    close(false);
  };

  useEffect(() => {
    if (!open) return;
    card.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") close(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (setup) return <TeamSetupWizard welcome={setup} onClose={() => setSetup(null)} onDone={() => setSetup(null)} />;
  if (!open) return null;
  const first = (user?.name || "").trim().split(/\s+/)[0];
  const steps: { icon: "chat" | "office" | "shield"; k: string }[] = [
    { icon: "chat", k: "1" }, { icon: "office", k: "2" }, { icon: "shield", k: "3" },
  ];
  return (
    <div className="fixed inset-0 z-[8800] flex items-end justify-center bg-ink/45 p-0 ac-fade sm:items-center sm:p-4" data-testid="welcome" onMouseDown={(e) => { if (e.target === e.currentTarget) close(false); }}>
      <div ref={card} tabIndex={-1} role="dialog" aria-modal="true" aria-label={t("welcome.aria")}
        className="wf-welcome relative max-h-[88dvh] w-full max-w-md overflow-y-auto overflow-x-hidden rounded-t-2xl border border-line bg-panel px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-4 text-center shadow-float outline-none focus-visible:shadow-float sm:max-h-[calc(100dvh-2rem)] sm:rounded-2xl sm:p-6">
        {!noMotion && balance > 0 && (
          <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-full overflow-hidden">
            {Array.from({ length: COINS }).map((_, i) => (
              <span key={i} className="wf-coin" style={{ left: `${(i * 97) % 100}%`, animationDelay: `${(i % 7) * 0.12 + 0.2}s`, animationDuration: `${1.5 + (i % 5) * 0.18}s` }}>
                <CoinIcon size={14 + (i % 3) * 3} />
              </span>
            ))}
          </div>
        )}
        <div className={`relative mx-auto mb-2 w-fit sm:mb-3 ${noMotion ? "" : "wf-wave"}`}><Wordmark variant="tile" size={44} className="sm:hidden" /><Wordmark variant="tile" size={64} className="hidden sm:block" /></div>
        <h2 className="relative text-[17px] font-semibold leading-snug tracking-tight text-ink sm:text-xl">{plan && team
          ? t(`e1.welcome.${plan.variant}.title`, { name: first || "", org: team.org_name, team: team.team?.name ?? "" })
          : first ? t("welcome.titleName", { name: first }) : t("welcome.title")}</h2>
        {!plan && <p className="relative mx-auto mt-1 max-w-sm text-[12.5px] leading-snug text-ink2 sm:mt-1.5 sm:text-[13.5px] sm:leading-relaxed">{t("welcome.sub")}</p>}

        {balance > 0 && (
          <div data-testid="welcome-coins" className="relative mx-auto mt-4 flex w-fit items-center gap-2 rounded-full border border-amber-300 bg-amber-100/70 px-4 py-1.5">
            <CoinIcon size={18} />
            <b className="font-mono text-[15px] text-amber-800">+{fmtNumber(shown)}</b>
            <span className="text-[12.5px] font-medium text-amber-800">{t("welcome.coins")}</span>
          </div>
        )}
        {balance > 0 && <p className="relative mt-1.5 hidden text-[11.5px] text-mute sm:block">{t("welcome.coinsHint")}</p>}

        {plan && team && <TeamWelcomeBody w={team} plan={plan} onPicked={setTeam} />}
        {/* phone: the three steps as one row of short chips (title only); from sm up, each with its explanation */}
        {!plan && <ol className="relative mt-3 grid grid-cols-3 gap-1.5 text-left sm:mt-5 sm:grid-cols-1 sm:gap-2">
          {steps.map((s) => (
            <li key={s.k} className="flex flex-col items-center gap-1 rounded-xl border border-line bg-panel2 px-2 py-2 text-center sm:flex-row sm:items-start sm:gap-3 sm:px-3 sm:py-2.5 sm:text-left">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent sm:mt-0.5 sm:h-7 sm:w-7"><Icon name={s.icon} size={13} /></span>
              <span className="min-w-0 text-[12.5px] leading-snug text-ink2"><b className="block text-[12px] text-ink sm:text-[13px]">{t(`welcome.step${s.k}.t`)}</b><span className="hidden sm:inline">{t(`welcome.step${s.k}.d${view !== "3d" && s.k !== "3" ? "List" : ""}`)}</span></span>
            </li>
          ))}
        </ol>}

        <div className="relative mt-4 flex flex-col gap-2 sm:mt-5 sm:flex-row-reverse">
          {plan?.primary !== "pickTeam" && (
            <button type="button" data-testid="welcome-start" onClick={primary} className="min-h-10 flex-1 rounded-lg bg-accent px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-accent-hover">
              {plan?.primary === "setup" ? t(team?.audience === "team" ? "e1.welcome.inviteTeam" : "e1.welcome.setupTeams") : t("welcome.start")}</button>
          )}
          {(!plan || plan.tour) && <button type="button" data-testid="welcome-tour" onClick={() => close(true)} className="min-h-10 flex-1 rounded-lg border border-line px-4 py-2.5 text-sm font-semibold text-ink transition hover:bg-panel2">{t("welcome.tour")}</button>}
          {plan && !plan.tour && <button type="button" data-testid="welcome-later" onClick={() => close(false)} className="min-h-10 flex-1 rounded-lg border border-line px-4 py-2.5 text-sm font-semibold text-ink transition hover:bg-panel2">{t("e1.welcome.later")}</button>}
        </div>
      </div>
    </div>
  );
}
