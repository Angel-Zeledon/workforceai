// Contract of the interface assistant: backend/internal/uiassist (types.go). The server validates every plan; the screen only
// runs what comes back and never submits a change without the person's own confirmation.

export type StepKind = "navigate" | "openTab" | "select" | "fill" | "askConfirm" | "answer" | "act";
export type Risk = "read" | "write" | "destructive";
export type FieldType = "text" | "textarea" | "number" | "email" | "date" | "select" | "bool" | "url" | "phone";

export interface Step {
  kind: StepKind;
  target?: string;
  params?: Record<string, string>;
  form?: string;
  field?: string;
  value?: string;
  action?: string;
  text?: string;
  /** filled in by the server */
  path?: string;
  tab?: string;
  label?: string;
  risk?: Risk;
}

export interface Plan {
  intent: "ui" | "ask";
  source: "model" | "rules";
  steps: Step[];
  trail?: string[];
  summary?: string;
  skipped?: string[];
  notice?: string;
}

/** What the screen offers (sent with the utterance). */
export interface TargetDecl { id: string; kind: "route" | "tab"; label: string; route?: string; tab?: string; aliases?: string[] }
export interface OptionDecl { value: string; label: string }
export interface FieldDecl {
  name: string; label: string; type: FieldType; options?: OptionDecl[];
  hidden?: boolean; readonly?: boolean; sensitive?: boolean; value?: string;
}
export interface ActionDecl { id: string; label: string; risk: Risk; bulk?: boolean }
export interface FormDecl { id: string; label: string; route: string; tab?: string; fields: FieldDecl[]; actions?: ActionDecl[] }

export interface PlanRequest {
  utterance: string;
  via: "voice" | "text";
  locale: string;
  route: string;
  tab?: string;
  targets: TargetDecl[];
  forms: FormDecl[];
  visible_form?: string;
  selection?: string;
  office?: string;
}

/** The live side of a form on screen: how to read and write its fields and run its actions. */
export interface FormHandle {
  /** current values by semantic field name */
  values: () => Record<string, string>;
  /** set one field; false when it cannot (not there, disabled) */
  set: (name: string, value: string) => boolean;
  /** run an action of the form: only called after the person confirmed (or for a read-only action) */
  run: (action: string) => void | Promise<void>;
  /** fields that are hidden or read-only right now */
  locked?: () => string[];
  /** options of select fields known only at run time */
  options?: () => Record<string, OptionDecl[]>;
  /** the live fields of a form whose fields come from data */
  fields?: () => FieldDecl[];
}

export interface Journal { form: string; field: string; before: string; after: string }
