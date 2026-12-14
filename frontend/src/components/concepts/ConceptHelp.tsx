"use client";
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useT } from "@/lib/i18n";
import { go } from "@/lib/navBridge";
import { Icon } from "../icons";
import { conceptOf, type Concept } from "./ConceptLegend";
import { CONCEPT_GUIDE, GUIDE_EN, type ConceptId } from "@/lib/conceptRegistry";
import { LANDING_URL } from "@/lib/config";

const POP_W = 320;

/**
 * "¿Qué es esto?" (proposal 5.4, point 4): a small "?" next to a title. It opens the sentence of the glossary, an example
 * and "Ver dónde se usa" (the screen of the concept): a popover under the button on a computer, a sheet from the bottom
 * on a phone. Closes with Esc, the X or a tap outside, and gives the focus back to the button.
 */
export function ConceptHelp(props: { concept: Concept; className?: string } | { id: ConceptId; className?: string }) {
  if ("id" in props) return <ConceptTip id={props.id} className={props.className} />;
  return <GlossaryHelp concept={props.concept} className={props.className} />;
}

const TIP_W = 288;

/**
 * Standard «(?)» of the whole app: `<ConceptHelp id="sod" />` next to a label. Hover, keyboard focus or a tap shows a small
 * box (concept.<id>.title / .body in the catalogs, registry in lib/conceptRegistry.ts) with an optional «Saber más» link to
 * the user guide. Esc closes; the box is fixed-positioned (no layout shift) and kept inside the viewport.
 */
function ConceptTip({ id, className = "" }: { id: ConceptId; className?: string }) {
  const { t, locale } = useT();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const tip = useRef<HTMLDivElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const uid = useId();
  const tipId = `concept-tip-${uid}`;
  const guide = CONCEPT_GUIDE[id];

  const clear = () => { if (timer.current) { clearTimeout(timer.current); timer.current = null; } };
  const show = (delay: number) => { clear(); timer.current = setTimeout(() => setOpen(true), delay); };
  const hide = (delay: number) => { clear(); timer.current = setTimeout(() => { setOpen(false); setPos(null); }, delay); };
  useEffect(() => clear, []);

  const place = useCallback(() => {
    const b = btn.current, p = tip.current;
    if (!b || !p) return;
    const r = b.getBoundingClientRect();
    const h = p.offsetHeight;
    const below = r.bottom + 8 + h <= window.innerHeight - 8 || r.top - 8 - h < 8;
    const top = below ? r.bottom + 8 : r.top - 8 - h;
    const left = Math.max(8, Math.min(r.left + r.width / 2 - TIP_W / 2, window.innerWidth - TIP_W - 8));
    setPos({ top: Math.max(8, top), left });
  }, []);

  useLayoutEffect(() => { if (open) place(); }, [open, place]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { clear(); setOpen(false); setPos(null); } };
    const onDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (tip.current?.contains(target) || btn.current?.contains(target)) return;
      clear(); setOpen(false); setPos(null);
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onDown, true);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onDown, true);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, place]);

  const guideHref = guide ? LANDING_URL + (locale === "en" && GUIDE_EN[guide] ? `en/guide/${GUIDE_EN[guide]}/` : `guia/${guide}/`) : null;

  return (
    <>
      <button ref={btn} type="button" data-testid={`concept-tip-${id}`} aria-label={t("concept.help.aria", { name: t(`concept.${id}.title`) })}
        aria-describedby={open ? tipId : undefined} aria-expanded={open}
        onMouseEnter={() => show(120)} onMouseLeave={() => hide(180)}
        onFocus={() => show(0)} onBlur={() => hide(120)}
        onClick={(e) => { e.preventDefault(); e.stopPropagation(); clear(); setOpen((v) => !v); }}
        className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full align-middle text-mute transition hover:text-accent focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent ${open ? "text-accent" : ""} ${className}`}>
        <Icon name="help" size={14} />
      </button>
      {open && typeof document !== "undefined" && createPortal(
        <div ref={tip} id={tipId} role="tooltip" data-testid="concept-tip-box" data-concept={id}
          onMouseEnter={clear} onMouseLeave={() => hide(180)}
          style={{ top: pos?.top ?? 0, left: pos?.left ?? 0, width: TIP_W, visibility: pos ? "visible" : "hidden" }}
          className="fixed z-[80] rounded-[10px] border border-line bg-panel p-3 text-left shadow-pop">
          <div className="text-[13px] font-semibold leading-tight text-ink">{t(`concept.${id}.title`)}</div>
          <p className="mt-1.5 text-[12.5px] leading-relaxed text-ink2">{t(`concept.${id}.body`)}</p>
          {guideHref && (
            <a href={guideHref} target="_blank" rel="noopener noreferrer" data-testid="concept-tip-more"
              className="mt-2 inline-flex items-center gap-1 text-[12px] font-semibold text-accent hover:underline">
              {t("concept.help.more")} <Icon name="chevron" size={12} />
            </a>
          )}
        </div>,
        document.body,
      )}
    </>
  );
}

function GlossaryHelp({ concept, className = "" }: { concept: Concept; className?: string }) {
  const { t } = useT();
  const c = conceptOf(concept);
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null); // null = bottom sheet (phone)
  const btn = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const uid = useId();
  const panelId = `concept-help-${uid}`;
  const name = t(`concepts.${concept}.name`);

  const place = useCallback(() => {
    const b = btn.current;
    if (!b) return;
    if (window.matchMedia("(max-width: 639px)").matches) { setPos(null); return; }
    const r = b.getBoundingClientRect();
    setPos({ top: r.bottom + 8, left: Math.max(8, Math.min(r.left - 12, window.innerWidth - POP_W - 8)) });
  }, []);

  const close = useCallback((focusBack: boolean) => {
    setOpen(false);
    if (focusBack) btn.current?.focus();
  }, []);

  useLayoutEffect(() => { if (open) place(); }, [open, place]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); close(true); } };
    const onDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (panel.current?.contains(target) || btn.current?.contains(target)) return;
      close(false);
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onDown, true);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    panel.current?.focus();
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onDown, true);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, place, close]);

  const sheet = pos === null;
  const where = c.where ?? c.href;

  return (
    <>
      <button ref={btn} type="button" data-testid={`concept-help-${concept}`} aria-haspopup="dialog" aria-expanded={open}
        aria-controls={open ? panelId : undefined} aria-label={t("concepts.help.aria", { name })} title={t("concepts.help.button")}
        onClick={() => setOpen((v) => !v)}
        className={`-my-2 -mx-1.5 inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-mute transition hover:bg-accent-soft hover:text-accent focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent sm:m-0 sm:h-6 sm:w-6 ${open ? "bg-accent-soft text-accent" : ""} ${className}`}>
        <Icon name="help" size={15} />
      </button>
      {open && typeof document !== "undefined" && createPortal(
        <>
          {sheet && <div aria-hidden className="fixed inset-0 z-[70] bg-ink/30" />}
          <div ref={panel} id={panelId} role="dialog" aria-modal={sheet ? true : undefined} aria-labelledby={`${panelId}-t`} tabIndex={-1}
            data-testid="concept-help-panel" data-concept={concept}
            style={sheet ? undefined : { top: pos.top, left: pos.left, width: POP_W }}
            className={`ac-pop fixed z-[71] border border-line bg-panel text-left shadow-pop outline-none ${sheet
              ? "inset-x-0 bottom-0 max-h-[80dvh] overflow-y-auto rounded-t-2xl px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3"
              : "rounded-xl p-4"}`}>
            {sheet && <div aria-hidden className="mx-auto mb-3 h-1 w-10 rounded-full bg-line-strong" />}
            <div className="flex items-start gap-2.5">
              <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${c.tint}`}><Icon name={c.icon} size={16} /></span>
              <div className="min-w-0 flex-1">
                <h2 id={`${panelId}-t`} className="text-[14px] font-semibold leading-tight text-ink">{name}</h2>
                <div className="mt-0.5 text-[11px] font-semibold uppercase tracking-wide text-mute">{t(`concepts.${concept}.what`)}</div>
              </div>
              <button type="button" data-testid="concept-help-close" onClick={() => close(true)} aria-label={t("concepts.help.close")}
                className="-m-1.5 flex h-10 w-10 shrink-0 items-center justify-center rounded text-mute transition hover:bg-panel2 hover:text-ink sm:m-0 sm:h-7 sm:w-7">
                <Icon name="x" size={14} />
              </button>
            </div>
            <p className="mt-2.5 text-[13px] leading-relaxed text-ink2">{t(`concepts.${concept}.body`)}</p>
            <p className="mt-1.5 text-[12px] leading-snug text-mute">{t(`concepts.${concept}.example`)}</p>
            <button type="button" data-testid="concept-help-where" onClick={() => { close(false); go(where); }}
              className="mt-3 inline-flex min-h-10 items-center gap-1 text-[12.5px] font-semibold text-accent hover:underline sm:min-h-0">
              {t("concepts.help.where")} <Icon name="chevron" size={13} />
            </button>
          </div>
        </>,
        document.body,
      )}
    </>
  );
}
