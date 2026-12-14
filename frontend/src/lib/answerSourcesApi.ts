/** Exact sources, sheet method and «Qué hizo»: the calls. An older backend (404) just means «nothing to show». */
import { ApiError, call } from "./api";
import { API_URL, MOCK } from "./config";
import { authFetch } from "./session";
import { methodDownloadPath, type PlainTraceData, type SheetMethodResult } from "./answerSourcesLogic";

export interface Located {
  found: boolean; kind?: string; version?: number; reason?: string;
  page?: number; pages?: number; sheet?: string; range?: string; slide?: number; slides?: number;
  text?: string; highlights?: { start: number; end: number }[]; regions?: { x: number; y: number; w: number; h: number }[];
  from_ocr?: boolean; contains?: boolean;
  rows?: { row: number; header?: boolean; cells: { ref: string; text: string; hit?: boolean; in?: boolean }[] }[];
}

/** The passage a citation points to. Throws the ApiError (404 = the person cannot open it or it does not exist). */
export async function locatePassage(path: string): Promise<Located> {
  if (MOCK) return { found: false, reason: "unavailable" };
  return call<Located>("GET", path);
}

export async function fetchPlainTrace(requestId: string): Promise<{ plain: PlainTraceData; access: string } | null> {
  try {
    return await call<{ plain: PlainTraceData; access: string }>("GET", `/requests/${encodeURIComponent(requestId)}/trace/plain`);
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 403)) return null;
    throw e;
  }
}

export async function fetchSheetMethod(artifactId: string, lang: string, version?: number): Promise<SheetMethodResult | null> {
  try {
    return await call<SheetMethodResult>("GET", `/artifacts/${encodeURIComponent(artifactId)}/method?lang=${encodeURIComponent(lang)}${version ? `&version=${version}` : ""}`);
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 400)) return null;
    throw e;
  }
}

/** The workbook WITH its formulas (not only the values), as a file for the browser to save. */
export async function downloadWorkbook(artifactId: string, version?: number): Promise<{ blob: Blob; name: string }> {
  if (MOCK) throw new Error("unavailable");
  const res = await authFetch(`${API_URL}${methodDownloadPath(artifactId, version)}`, { cache: "no-store" });
  if (!res.ok) throw new ApiError(`GET export -> ${res.status}`, res.status);
  const name = /filename="?([^";]+)"?/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "analisis.xlsx";
  return { blob: await res.blob(), name };
}
