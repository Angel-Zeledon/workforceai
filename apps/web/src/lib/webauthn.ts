/**
 * WebAuthn (security keys, passkeys) glue between the API's JSON and the
 * browser's `navigator.credentials`.
 *
 * The API sends `publicKey` options with every binary field as base64url
 * text and expects the browser's answer back the same way; the browser
 * wants and returns ArrayBuffers. These helpers convert both directions.
 */

/** base64url (no padding) -> bytes. */
export function base64urlToBuffer(text: string): ArrayBuffer {
  const b64 = text.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (text.length % 4)) % 4);
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes.buffer;
}

/** bytes -> base64url (no padding). */
export function bufferToBase64url(buf: ArrayBuffer | ArrayBufferView): string {
  const bytes =
    buf instanceof ArrayBuffer ? new Uint8Array(buf) : new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
  let bin = '';
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

/** True when this browser can use security keys / passkeys. */
export function webauthnSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof (window as { PublicKeyCredential?: unknown }).PublicKeyCredential !== 'undefined' &&
    typeof navigator !== 'undefined' &&
    !!navigator.credentials
  );
}

type Json = Record<string, unknown>;

function withIds(list: unknown): unknown {
  if (!Array.isArray(list)) return list;
  return list.map((c: Json) => (typeof c?.id === 'string' ? { ...c, id: base64urlToBuffer(c.id) } : c));
}

/** API registration options -> `PublicKeyCredentialCreationOptions`. */
export function creationOptions(options: Json): PublicKeyCredentialCreationOptions {
  const user = (options.user ?? {}) as Json;
  return {
    ...(options as object),
    challenge: base64urlToBuffer(String(options.challenge ?? '')),
    user: { ...user, id: base64urlToBuffer(String(user.id ?? '')) },
    excludeCredentials: withIds(options.excludeCredentials ?? []),
  } as PublicKeyCredentialCreationOptions;
}

/** API sign-in options -> `PublicKeyCredentialRequestOptions`. */
export function requestOptions(options: Json): PublicKeyCredentialRequestOptions {
  return {
    ...(options as object),
    challenge: base64urlToBuffer(String(options.challenge ?? '')),
    allowCredentials: withIds(options.allowCredentials ?? []),
  } as PublicKeyCredentialRequestOptions;
}

/** The browser's credential -> JSON the API verifies (binary fields as base64url). */
export function credentialToJson(cred: PublicKeyCredential): Json {
  const r = cred.response as AuthenticatorResponse & {
    attestationObject?: ArrayBuffer;
    authenticatorData?: ArrayBuffer;
    signature?: ArrayBuffer;
    userHandle?: ArrayBuffer | null;
    getTransports?: () => string[];
  };
  const response: Json = { clientDataJSON: bufferToBase64url(r.clientDataJSON) };
  if (r.attestationObject) response.attestationObject = bufferToBase64url(r.attestationObject);
  if (r.authenticatorData) response.authenticatorData = bufferToBase64url(r.authenticatorData);
  if (r.signature) response.signature = bufferToBase64url(r.signature);
  if (r.userHandle) response.userHandle = bufferToBase64url(r.userHandle);
  if (typeof r.getTransports === 'function') response.transports = r.getTransports();
  return { id: cred.id, rawId: bufferToBase64url(cred.rawId), type: cred.type, response };
}

/** Thrown when the person cancelled or the browser gave no credential. */
export class WebauthnCancelled extends Error {
  constructor() {
    super('webauthn cancelled');
    this.name = 'WebauthnCancelled';
  }
}

function asCancel(err: unknown): never {
  // NotAllowedError = dismissed or timed out; AbortError = aborted.
  const name = (err as { name?: string } | null)?.name;
  if (name === 'NotAllowedError' || name === 'AbortError') throw new WebauthnCancelled();
  throw err;
}

/** Ask the authenticator to sign the sign-in challenge. */
export async function getAssertion(options: Json): Promise<Json> {
  let cred: Credential | null = null;
  try {
    cred = await navigator.credentials.get({ publicKey: requestOptions(options) });
  } catch (err) {
    asCancel(err);
  }
  if (!cred) throw new WebauthnCancelled();
  return credentialToJson(cred as PublicKeyCredential);
}

/** Ask the authenticator to create a new credential for this account. */
export async function createCredential(options: Json): Promise<Json> {
  let cred: Credential | null = null;
  try {
    cred = await navigator.credentials.create({ publicKey: creationOptions(options) });
  } catch (err) {
    asCancel(err);
  }
  if (!cred) throw new WebauthnCancelled();
  return credentialToJson(cred as PublicKeyCredential);
}
