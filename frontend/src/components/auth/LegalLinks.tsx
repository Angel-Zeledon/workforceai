"use client";
import { useT } from "@/lib/i18n";
import { legalUrl, type LegalPage } from "@/lib/config";

/**
 * Links to the legal pages (single set on mymlflow.com; on-premise: the company's own pages, or none). Nothing is rendered
 * when no page has an address, so an installation without internet shows no dead link.
 */
export function LegalLinks({ pages = ["terms", "privacy"], className = "" }: { pages?: LegalPage[]; className?: string }) {
  const { t, locale } = useT();
  const links = pages.map((p) => ({ p, href: legalUrl(locale, p) })).filter((l) => l.href);
  if (links.length === 0) return null;
  return (
    <nav aria-label={t("legal.nav")} data-testid="legal-links" className={`flex flex-wrap gap-x-3 text-[11.5px] text-mute ${className}`}>
      {links.map((l) => (
        <a key={l.p} href={l.href} target="_blank" rel="noopener noreferrer" data-testid={`legal-link-${l.p}`} className="inline-block py-1 hover:text-accent hover:underline">{t(`legal.page.${l.p}`)}</a>
      ))}
    </nav>
  );
}

/**
 * The consent box of every way in (company sign-up, trial, invitation). Unticked by default: the person accepts the terms
 * and states they read the privacy notice. The server refuses the request without it and keeps the version accepted.
 */
export function ConsentBox({ checked, onChange, testid = "consent" }: { checked: boolean; onChange: (v: boolean) => void; testid?: string }) {
  const { t, locale } = useT();
  const terms = legalUrl(locale, "terms"), privacy = legalUrl(locale, "privacy");
  const link = (href: string, label: string, id: string) => href
    ? <a href={href} target="_blank" rel="noopener noreferrer" data-testid={id} className="font-medium text-accent hover:underline">{label}</a>
    : <span>{label}</span>;
  return (
    <div className="space-y-1">
      <label className="flex items-start gap-2 text-[12.5px] leading-snug text-ink2">
        <input data-testid={testid} type="checkbox" required checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-0.5 shrink-0" />
        <span>
          {t("legal.consent.a")} {link(terms, t("legal.consent.terms"), `${testid}-terms`)} {t("legal.consent.b")} {link(privacy, t("legal.consent.privacy"), `${testid}-privacy`)}{t("legal.consent.c")}
        </span>
      </label>
      <p className="pl-6 text-[11px] leading-snug text-mute">{t("legal.consent.law")}</p>
    </div>
  );
}
