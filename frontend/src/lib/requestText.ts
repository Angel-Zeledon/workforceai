/** The text a person reads for a request: the delimited blocks the backend appends for the agents ([attachments],
 *  [work folder]) never show on screen (QA 2026-12-02: a request title showed "[attachments] Archivos adjuntos por el
 *  usuario (léelos con fs.read si los necesitas): ... [/attachments]"). */
export function visibleRequestText(text: string): string {
  if (!text) return text;
  return text
    .replace(/\[\[(?:lang|meeting|debate|draft|format)(?::[^\]]*)?\]\]\s*/gi, "") // routing markers: [[lang:es]] [[meeting:sales]]
    .replace(/\n*\[attachments\][\s\S]*?\[\/attachments\]/g, "")
    .replace(/\n*[^\n]*\n\[work folder\][\s\S]*?\[\/work folder\]/g, "")
    .replace(/\n*\[work folder\][\s\S]*?\[\/work folder\]/g, "")
    .trim();
}
