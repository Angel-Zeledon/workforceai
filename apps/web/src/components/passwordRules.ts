/** UTF-8 byte length: the API (bcrypt) limits passwords in bytes, not characters. */
export const MAX_PASSWORD_BYTES = 72;
export const MIN_PASSWORD = 10;

export function passwordBytes(value: string): number {
  return new TextEncoder().encode(value).length;
}
