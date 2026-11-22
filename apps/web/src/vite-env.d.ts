/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Product name shown in the shell and in `document.title`. */
  readonly VITE_APP_NAME?: string;
  /** Public marketing site (the logo / "back to site" links). */
  readonly VITE_SITE_URL?: string;
  /** Sales address behind the demo "Contact sales" links. */
  readonly VITE_SALES_EMAIL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
