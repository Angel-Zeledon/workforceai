import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  WebauthnCancelled,
  base64urlToBuffer,
  bufferToBase64url,
  createCredential,
  creationOptions,
  credentialToJson,
  getAssertion,
  requestOptions,
  webauthnSupported,
} from './webauthn';

const bytes = (buf: ArrayBuffer) => [...new Uint8Array(buf)];

describe('base64url', () => {
  it('round-trips every byte value without padding', () => {
    const all = new Uint8Array(256).map((_, i) => i);
    const text = bufferToBase64url(all.buffer);
    expect(text).not.toMatch(/[+/=]/);
    expect(bytes(base64urlToBuffer(text))).toEqual([...all]);
  });

  it('decodes the url-safe alphabet', () => {
    expect(bytes(base64urlToBuffer('-_8'))).toEqual([0xfb, 0xff]);
    expect(bufferToBase64url(new Uint8Array([0xfb, 0xff]))).toBe('-_8');
    expect(bytes(base64urlToBuffer(''))).toEqual([]);
  });
});

describe('options', () => {
  it('turns the registration challenge, user id and excluded ids into buffers', () => {
    const o = creationOptions({
      challenge: 'AQID',
      rp: { id: 'example.com', name: 'x' },
      user: { id: 'dTE', name: 'ada@example.com', displayName: 'Ada' },
      excludeCredentials: [{ type: 'public-key', id: 'BAU' }],
      pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
    });
    expect(bytes(o.challenge as ArrayBuffer)).toEqual([1, 2, 3]);
    expect(bytes(o.user.id as ArrayBuffer)).toEqual([0x75, 0x31]); // "u1"
    expect(o.user.name).toBe('ada@example.com');
    expect(bytes(o.excludeCredentials![0]!.id as ArrayBuffer)).toEqual([4, 5]);
    expect(o.rp.id).toBe('example.com');
  });

  it('turns the sign-in challenge and allowed ids into buffers', () => {
    const o = requestOptions({ challenge: 'AQID', rpId: 'example.com', allowCredentials: [{ type: 'public-key', id: 'BAU' }] });
    expect(bytes(o.challenge as ArrayBuffer)).toEqual([1, 2, 3]);
    expect(bytes(o.allowCredentials![0]!.id as ArrayBuffer)).toEqual([4, 5]);
    expect(o.rpId).toBe('example.com');
  });
});

function fakeAssertion() {
  return {
    id: 'BAU',
    rawId: new Uint8Array([4, 5]).buffer,
    type: 'public-key',
    response: {
      clientDataJSON: new Uint8Array([1]).buffer,
      authenticatorData: new Uint8Array([2]).buffer,
      signature: new Uint8Array([3]).buffer,
      userHandle: null,
    },
  } as unknown as PublicKeyCredential;
}

describe('credentials', () => {
  const original = Object.getOwnPropertyDescriptor(navigator, 'credentials');
  afterEach(() => {
    if (original) Object.defineProperty(navigator, 'credentials', original);
    else delete (navigator as { credentials?: unknown }).credentials;
    delete (window as { PublicKeyCredential?: unknown }).PublicKeyCredential;
  });

  it('serialises an assertion with base64url fields', () => {
    expect(credentialToJson(fakeAssertion())).toEqual({
      id: 'BAU',
      rawId: 'BAU',
      type: 'public-key',
      response: { clientDataJSON: 'AQ', authenticatorData: 'Ag', signature: 'Aw' },
    });
  });

  it('serialises an attestation', () => {
    const cred = {
      id: 'BAU',
      rawId: new Uint8Array([4, 5]).buffer,
      type: 'public-key',
      response: {
        clientDataJSON: new Uint8Array([1]).buffer,
        attestationObject: new Uint8Array([9]).buffer,
        getTransports: () => ['usb'],
      },
    } as unknown as PublicKeyCredential;
    expect(credentialToJson(cred).response).toEqual({ clientDataJSON: 'AQ', attestationObject: 'CQ', transports: ['usb'] });
  });

  it('reports support only with PublicKeyCredential and navigator.credentials', () => {
    expect(webauthnSupported()).toBe(false);
    (window as { PublicKeyCredential?: unknown }).PublicKeyCredential = function PublicKeyCredential() {};
    Object.defineProperty(navigator, 'credentials', { value: { get: vi.fn() }, configurable: true });
    expect(webauthnSupported()).toBe(true);
  });

  it('getAssertion passes buffers to the browser and returns JSON', async () => {
    const get = vi.fn().mockResolvedValue(fakeAssertion());
    Object.defineProperty(navigator, 'credentials', { value: { get }, configurable: true });
    const out = await getAssertion({ challenge: 'AQID', allowCredentials: [] });
    const arg = get.mock.calls[0]![0] as { publicKey: PublicKeyCredentialRequestOptions };
    expect(bytes(arg.publicKey.challenge as ArrayBuffer)).toEqual([1, 2, 3]);
    expect(out.rawId).toBe('BAU');
  });

  it('a dismissed prompt becomes WebauthnCancelled', async () => {
    const err = Object.assign(new Error('no'), { name: 'NotAllowedError' });
    Object.defineProperty(navigator, 'credentials', {
      value: { get: vi.fn().mockRejectedValue(err), create: vi.fn().mockResolvedValue(null) },
      configurable: true,
    });
    await expect(getAssertion({ challenge: 'AQID' })).rejects.toBeInstanceOf(WebauthnCancelled);
    await expect(createCredential({ challenge: 'AQID', user: { id: 'AQ' } })).rejects.toBeInstanceOf(WebauthnCancelled);
  });

  it('other browser errors pass through', async () => {
    const err = Object.assign(new Error('bad'), { name: 'SecurityError' });
    Object.defineProperty(navigator, 'credentials', { value: { get: vi.fn().mockRejectedValue(err) }, configurable: true });
    await expect(getAssertion({ challenge: 'AQID' })).rejects.toBe(err);
  });
});
