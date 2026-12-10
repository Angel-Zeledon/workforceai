import type { ErpProfile, ErpReport, ErpReportLine } from "./erpProfilesApi";

/** Name of a profile for the screen ("" = none). */
export const profileName = (profiles: ErpProfile[], id: string | undefined): string => profiles.find((p) => p.id === id)?.name ?? "";

/** Event types a trigger can listen to on a connection with that profile. */
export const eventsOfProfile = (profiles: ErpProfile[], id: string | undefined): string[] => (profiles.find((p) => p.id === id)?.events ?? []).map((e) => e.id);

/** Connections that carry a profile (only those can feed an ERP-event trigger). */
export const erpConnections = <C extends { source?: { profile?: string } | null }>(conns: C[]): C[] => conns.filter((c) => !!c.source?.profile);

/** Lines of the report the admin should look at first: a read-only mark on something that writes. */
export const conflictLines = (r: ErpReport): ErpReportLine[] => r.lines.filter((l) => l.conflict);
export const sensitiveLines = (r: ErpReport): ErpReportLine[] => r.lines.filter((l) => l.critical);
export const writeLines = (r: ErpReport): ErpReportLine[] => r.lines.filter((l) => l.kind === "write");
