/** Full-page navigation to the public legal pages (a seam so tests do not navigate jsdom). */
export function redirectTo(url: string): void {
  window.location.replace(url);
}
