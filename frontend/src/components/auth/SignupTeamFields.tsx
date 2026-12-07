"use client";
import type { ReactNode } from "react";
import { useT } from "@/lib/i18n";
import { PROFESSIONS, type Profession } from "@/lib/teamsLogic";
import { inputCls } from "../connections/shared";

/**
 * E1 sign-up questions (docs/architecture/equipos-oficinas.md §6): the company name and "what do you do?". Every new
 * account is a company, so there is nothing to choose about who it is for. When the address can enter its company (verified domain), it offers that instead
 * of creating another organization.
 */
export function SignupTeamFields({ profession, setProfession, org, setOrg, joinOrg, join, setJoin }: {
  profession: Profession | ""; setProfession: (p: Profession) => void;
  org: string; setOrg: (v: string) => void;
  joinOrg: string; join: boolean; setJoin: (v: boolean) => void;
}) {
  const { t } = useT();
  return (
    <>
      {joinOrg && (
        <div data-testid="signup-join" className="rounded-[10px] border border-accent/30 bg-accent-soft px-3 py-2.5 text-[12.5px] leading-snug text-ink2">
          <p>{t("e1.signup.join.body", { org: joinOrg })}</p>
          <label className="mt-2 flex items-center gap-2 font-medium text-ink">
            <input type="checkbox" data-testid="signup-join-toggle" checked={join} onChange={(e) => setJoin(e.target.checked)} />
            {t("e1.signup.join.toggle", { org: joinOrg })}
          </label>
        </div>
      )}
      {!join && (
        <Field label={t("e1.signup.org")}>
          <input data-testid="auth-org" autoComplete="organization" required className={inputCls} value={org} onChange={(e) => setOrg(e.target.value)} />
        </Field>
      )}
      <Field label={t("e1.signup.profession")}>
        <select data-testid="signup-profession" required className={inputCls} value={profession} onChange={(e) => setProfession(e.target.value as Profession)}>
          <option value="" disabled>{t("e1.signup.professionPick")}</option>
          {PROFESSIONS.map((p) => <option key={p} value={p}>{t(`e1.profession.${p}`)}</option>)}
        </select>
      </Field>
      {profession && <p data-testid="signup-agents-hint" className="-mt-1 text-[11px] text-mute">{t(`e1.agentsHint.${profession}`)}</p>}
    </>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block text-xs font-medium text-ink2">
      <span className="mb-1 block">{label}</span>
      {children}
    </label>
  );
}
