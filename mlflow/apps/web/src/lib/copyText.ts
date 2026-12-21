/**
 * Copy `text`; true only when it really was copied, so "Copied" is never shown
 * for a key or code the person cannot see again.
 *
 * Browsers offer `navigator.clipboard` on https and localhost only. An
 * installation served over plain http falls back to selecting a hidden field.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Missing (plain http) or denied: use the selection.
  }
  const before = document.activeElement as HTMLElement | null;
  const field = document.createElement('textarea');
  field.value = text;
  field.readOnly = true;
  field.setAttribute('aria-hidden', 'true');
  field.style.cssText = 'position:fixed;top:0;left:0;opacity:0;pointer-events:none';
  // Inside the open dialog, whose focus trap would take the focus back.
  (before?.closest('[role="dialog"],dialog') ?? document.body).appendChild(field);
  field.focus();
  field.select();
  let ok = false;
  try {
    ok = document.execCommand('copy');
  } catch {
    ok = false;
  }
  field.remove();
  before?.focus();
  return ok;
}
