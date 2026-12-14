/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_URL?: string;
  /** "1" in the public demo build: hides the internal Vận hành (ops) tab. */
  readonly VITE_PUBLIC?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
