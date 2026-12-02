export declare function bytesToBase64(bytes: Uint8Array): string;
export interface HostBridgeOptions {
  win: { addEventListener: (t: string, f: (e: never) => void) => void; removeEventListener: (t: string, f: (e: never) => void) => void };
  parent: { postMessage: (m: unknown, origin: string) => void } | null;
  appOrigin: string;
  contents: {
    get: (path: string, opts?: object) => Promise<any>;
    save: (path: string, model: object) => Promise<unknown>;
    delete: (path: string) => Promise<unknown>;
  };
  runCommand: (command: string, args?: object) => Promise<unknown>;
  readNotebook?: (path: string) => unknown;
  discardDocuments?: () => unknown;
  needsKernelWrite?: () => boolean;
  writeKernelFile?: (name: string, base64: string) => Promise<unknown>;
  maxNotebookBytes?: number;
  maxFileBytes?: number;
}
export declare function createHostBridge(opts: HostBridgeOptions): { start: () => void; stop: () => void };
