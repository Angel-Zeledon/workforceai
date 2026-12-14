export declare const NS: 'pycaret-notebook';
export declare const VERSION: 2;
export declare const REQUESTS: readonly string[];
export declare const EVENTS: readonly string[];
export declare const MAX_ID_LEN: number;
export declare const NOTEBOOK_PATH_RE: RegExp;
export declare const FILE_NAME_RE: RegExp;
export declare function utf8Length(text: string): number;
export declare function isEnvelope(
  data: unknown,
): data is { ns: 'pycaret-notebook'; v: 2; type: string; [key: string]: unknown };
export declare function makeMessage(
  type: string,
  fields?: Record<string, unknown>,
): { ns: 'pycaret-notebook'; v: 2; type: string; [key: string]: unknown };
