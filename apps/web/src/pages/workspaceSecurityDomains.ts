/** "acme.com, acme.es" -> ['acme.com', 'acme.es'] */
export function parseDomains(raw: string): string[] {
  return raw
    .split(/[\s,;]+/)
    .map((d) => d.trim().toLowerCase().replace(/^@/, ''))
    .filter(Boolean);
}
