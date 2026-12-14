/** `JBSW Y3DP EHPK 3PXP`: an authenticator secret grouped in fours, easier to type by hand. */
export function groupSecret(secret: string): string {
  return secret.replace(/\s+/g, '').replace(/(.{4})(?=.)/g, '$1 ');
}
