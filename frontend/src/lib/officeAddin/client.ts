import { API_URL } from "../config";
import { addinErrorKey, type Answer, type AskBody } from "./core";

/** The only thing the task pane talks to: our API under /m365/addin (backend/internal/api/m365_addin.go). No model, no Microsoft Graph. */

export class AddinError extends Error {
  constructor(public status: number, public code: string | undefined, public key: string) { super(key); }
}

export interface Me { name: string; email: string; locale: "es" | "en" | "pt"; method: "sso" | "session"; agents: { id: string; name: string; role: string }[]; drive: boolean }
export interface DriveFile { file_id: string; name: string; path?: string; mime?: string; size?: number }

export interface TokenSource {
  /** A token for the API: the Entra token of Office SSO, or our own session's. `fresh` asks for a new one (the last was refused). */
  get(fresh: boolean): Promise<string>;
}

export class AddinClient {
  constructor(private src: TokenSource, private org: string, private base: string = API_URL) {}

  private url(path: string, extra?: Record<string, string>): string {
    const q = new URLSearchParams(extra);
    if (this.org) q.set("org", this.org); // a hint only: the server refuses it when it is not the company of the signed-in person
    return `${this.base}/m365/addin${path}?${q.toString()}`;
  }

  private async request(path: string, init: RequestInit & { extra?: Record<string, string> } = {}): Promise<Response> {
    for (let attempt = 0; ; attempt++) {
      const token = await this.src.get(attempt > 0);
      const res = await fetch(this.url(path, init.extra), { ...init, cache: "no-store", headers: { ...(init.headers ?? {}), Authorization: `Bearer ${token}` } });
      if (res.status === 401 && attempt === 0) continue; // one retry with a fresh token
      if (!res.ok) {
        let code: string | undefined;
        try { code = ((await res.json()) as { code?: string }).code; } catch { /* no body */ }
        throw new AddinError(res.status, code, addinErrorKey(res.status, code));
      }
      return res;
    }
  }

  async me(): Promise<Me> { return (await this.request("/me")).json(); }

  async ask(b: AskBody, idempotencyKey: string): Promise<Answer> {
    const res = await this.request("/ask", { method: "POST", body: JSON.stringify(b), headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey } });
    return res.json();
  }

  async turn(agent: string, turn: string, format: string): Promise<Answer> {
    return (await this.request(`/turns/${encodeURIComponent(turn)}`, { extra: { agent, format } })).json();
  }

  async searchFiles(q: string): Promise<DriveFile[]> {
    const r = (await (await this.request("/drive/search", { extra: { q, limit: "20" } })).json()) as { hits?: DriveFile[] };
    return (r.hits ?? []).slice(0, 20);
  }

  async fileText(id: string): Promise<string> {
    const j = (await (await this.request(`/drive/files/${encodeURIComponent(id)}/text`, { extra: { max_chars: "60000" } })).json()) as { text?: string };
    return j.text ?? "";
  }

  async fileBytes(id: string): Promise<Uint8Array> {
    return new Uint8Array(await (await this.request(`/drive/files/${encodeURIComponent(id)}/content`)).arrayBuffer());
  }
}
