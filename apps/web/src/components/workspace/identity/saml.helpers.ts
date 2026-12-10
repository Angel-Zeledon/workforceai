/**
 * Split pasted text into PEM certificates. Accepts several
 * `-----BEGIN CERTIFICATE-----` blocks, or one bare base64 body (what many
 * identity providers show), and drops blank input.
 */
export function splitPems(text: string): string[] {
  const trimmed = text.trim();
  if (!trimmed) return [];
  const blocks = trimmed.match(/-----BEGIN CERTIFICATE-----[\s\S]*?-----END CERTIFICATE-----/g);
  if (blocks) return blocks.map((b) => b.trim());
  return [trimmed];
}
