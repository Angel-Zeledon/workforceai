export type CredMode = "company" | "person" | "person_required";

/** The mode a connection is in (company when it says nothing). */
export const credModeOf = (c: { source?: unknown }): CredMode => {
  const m = (c.source as { oauth?: { cred_mode?: string } } | undefined)?.oauth?.cred_mode;
  return m === "person" || m === "person_required" ? m : "company";
};

/** What the screen says about the way back from the consent screen: connected, or a reason that is not technical. */
export function returnState(search: string): "connected" | "denied" | "failed" | undefined {
  const q = new URLSearchParams(search);
  if (!q.has("personal")) return undefined;
  if (q.has("connected")) return "connected";
  const e = q.get("error");
  if (!e) return undefined;
  return e === "consent_denied" ? "denied" : "failed";
}
