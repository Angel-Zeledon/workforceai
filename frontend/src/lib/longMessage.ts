/** A pasted text longer than the chat allows (the backend refuses > 4000 characters) travels as a .txt attachment:
 *  the message keeps its opening line, the agent reads the whole text from the file (QA case 18: the send just failed
 *  with "No se pudo enviar el mensaje"). */
export const LONG_MESSAGE_LIMIT = 3900;

export function needsAttachment(text: string): boolean {
  return [...text].length > LONG_MESSAGE_LIMIT;
}

/** The short message that goes with the attached text: its first ~200 characters on one line, then the note. */
export function shortMessage(text: string, note: string): string {
  const one = text.replace(/\s+/g, " ").trim();
  const chars = [...one];
  const head = chars.length > 200 ? chars.slice(0, 200).join("").replace(/\s+\S*$/, "") + "…" : one;
  return `${head}\n\n${note}`;
}

/** The attachment's file name: "mensaje-2026-12-02-0318.txt". */
export function attachmentName(now: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `mensaje-${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())}-${p(now.getHours())}${p(now.getMinutes())}.txt`;
}
