/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Product name shown in the shell and in `document.title`. */
  readonly VITE_APP_NAME?: string;
  /** Public marketing site (the logo / "back to site" links). */
  readonly VITE_SITE_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
