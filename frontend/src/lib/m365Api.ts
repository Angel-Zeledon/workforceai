import { call } from "./api";
import { API_URL } from "./config";
import { authFetch } from "./session";
import type { M365Input, M365View } from "./m365Logic";

/** Contract: backend/internal/api/m365.go. */
export const m365Api = {
  settings: () => call<M365View>("GET", "/m365/settings"),
  save: (b: M365Input) => call<M365View>("PUT", "/m365/settings", b),
  /** The Microsoft sign-in address where an administrator of the claimed tenant proves it is the company's. */
  verifyStart: () => call<{ url?: string; verified?: boolean }>("POST", "/m365/verify/start", {}),
  disconnect: () => call<{ disconnected: boolean }>("DELETE", "/m365/settings"),
  /** The two packages are zips: they are fetched with the session and handed to the browser as a download. */
  download: async (what: "teams-app" | "addin-manifests", filename: string): Promise<void> => {
    const res = await authFetch(`${API_URL}/m365/${what}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`GET /m365/${what} -> ${res.status}`);
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
};
