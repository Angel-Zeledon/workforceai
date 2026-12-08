// Logic of the contract screen (Corporativo plan). Pure functions: the server decides who may read the contract and
// what it says; the screen only presents it. Run the tests with: node --test src/lib/contractLogic.test.mjs

export interface MoneyLocale { locale: "es" | "en" | "pt" }

const BCP47 = { es: "es-CR", en: "en-US", pt: "pt-BR" } as const;

/** An amount in the contract's currency ("MXN 1,500"). Never the model's cost in USD. */
export function money(n: number, currency: string, locale: "es" | "en" | "pt" = "es"): string {
  try {
    return new Intl.NumberFormat(BCP47[locale], { style: "currency", currency, maximumFractionDigits: 2 }).format(n);
  } catch {
    return `${currency} ${new Intl.NumberFormat(BCP47[locale], { maximumFractionDigits: 2 }).format(n)}`;
  }
}

export type PoolState = "ok" | "warn" | "over";

/** The key of the text that says where the consumption stands. */
export const stateKey = (s: PoolState) => `corpplan.state.${s}` as const;

/** The key of the overage rule's sentence; an unknown rule is shown as the safe one («se avisa y se pide aprobación»). */
export function ruleKey(rule: string): "corpplan.rule.bill_excess" | "corpplan.rule.warn_and_approve" {
  return rule === "bill_excess" ? "corpplan.rule.bill_excess" : "corpplan.rule.warn_and_approve";
}

/** The pool's title key ("" = the contract has no pool). */
export function poolKey(period: string): "corpplan.pool.monthly" | "corpplan.pool.annual" | "" {
  return period === "monthly" ? "corpplan.pool.monthly" : period === "annual" ? "corpplan.pool.annual" : "";
}

/** The width of the bar, 0 to 100 (the consumption may pass 100: the bar stops, the overage line says the rest). */
export const barPercent = (p: number) => Math.max(0, Math.min(100, Math.round(p)));

/** A limit of 0 means «sin límite» (nothing sets it). */
export const limitText = (n: number, unlimited: string, fmt: (n: number) => string = String) => (n > 0 ? fmt(n) : unlimited);
