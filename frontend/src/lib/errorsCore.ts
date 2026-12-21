/**
 * Pure part of the central error translator (no imports: unit-tested with node --test). `classifyError` turns anything a
 * screen can catch (the API layer's error classes, a Response, a network TypeError, a status inside "METHOD path -> 409")
 * into i18n keys; `describeError` (errors.ts) renders them in the active language. Nothing here ever returns a raw code,
 * a status line or the text of an exception: the person reads what is happening and what to do.
 */

export interface ErrFacts {
  status: number; code: string; ref: string; network: boolean; timeout: boolean;
  /** The names a coded refusal carries (which department, which file), for the {…} of its phrase. */
  params?: Record<string, string>;
}

export interface ErrContext {
  /** Who can grant access ("tu administradora Ana"): completes a 403 with "Pídeselo a {who}". */
  who?: string;
  /** i18n key of the screen's own "No se pudo guardar"-style title, used when nothing more specific is known. */
  fallbackKey?: string;
}

export type ErrKind =
  | "network" | "timeout" | "session" | "forbidden" | "notfound" | "conflict" | "invalid" | "toolarge" | "unsupported"
  | "locked" | "ratelimit" | "limit" | "unavailable" | "server" | "unknown" | "code";

export interface ErrParts {
  kind: ErrKind;
  titleKey: string;
  detailKey?: string;
  actionKey?: string;
  vars: Record<string, string | number>;
  retry: boolean;
  ref?: string;
  /** Nothing known about it: the caller adds a reference (the backend's, or one made here and logged) for support. */
  needsRef: boolean;
}

/** Codes the backend sends that only restate an HTTP class: the status (or this fallback) picks the phrase. */
const GENERIC_CODE_STATUS: Record<string, number> = {
  forbidden: 403, not_found: 404, conflict: 409, invalid: 400, invalid_args: 400, invalid_request: 400, bad_request: 400,
  internal: 500, unauthorized: 401, rate_limited: 429, rate_limit: 429, export_rate_limited: 429, request_failed: 0, failed: 0, unknown_error: 0,
  file_not_found: 404,
};

/** Backend error code -> id of its human phrase (`err.c.<id>`). Several codes can share a phrase. */
export const CODE_PHRASE: Record<string, string> = {
  // treasury, compliance and quality records: every refusal is a code
  tre_sod: "trade_sod", grc_sod: "trade_sod", qe_sod: "trade_sod", tre_already_approved: "trade_sod",
  tre_no_power: "trade_power", tre_power_expired: "trade_power", tre_power_limit: "trade_power",
  grc_independence: "trade_independence",
  ofi_other_office: "trade_office", ofi_not_a_department: "trade_office", ofi_office_required: "trade_office", ofi_leader_only: "trade_office",
  qe_not_ehs_office: "trade_not_ehs",
  qe_photo_not_image: "unsupported_file", qe_photo_unavailable: "drive_unavailable", qe_photo_no_folder: "drive_unavailable", qe_photo_save: "drive_unavailable",
  qe_doc_draft: "trade_doc", qe_doc_expired: "trade_doc", qe_doc_obsolete: "trade_doc", qe_doc_not_yet: "trade_doc",
  qe_too_early: "trade_wait",
  tre_ben_blocked: "trade_payee", tre_ben_unknown: "trade_payee", tre_ben_unverified: "trade_payee", tre_blocked: "trade_payee", tre_blocked_beneficiary: "trade_payee", tre_duplicate_in_batch: "trade_payee", tre_duplicate_recent: "trade_payee", tre_no_lines: "trade_payee",
  tre_statement_unreadable: "trade_file", tre_items_unreadable: "trade_file", ofi_bad_file: "trade_file", qe_attachment: "trade_file", tre_template_unusable: "trade_file",
  ofi_bad_state: "trade_state", ofi_not_found: "trade_state", grc_not_ready_to_close: "trade_state", qe_not_ready_to_close: "trade_state", qe_root_cause_first: "trade_state", qe_plan_required: "trade_state", grc_plan_required: "trade_state", qe_nc_exists: "trade_state", qe_inspection_incomplete: "trade_state", tre_account_closed: "trade_state", grc_audit_required: "trade_state", grc_deficiency_required: "trade_state", grc_accept_needs_reason: "trade_state", grc_already_attested: "trade_state",
  ofi_bad_amount: "trade_input", ofi_bad_date: "trade_input", ofi_instructions: "trade_input", ofi_required: "trade_input", ofi_too_long: "trade_input", ofi_too_many: "trade_input", grc_action_date: "trade_input", grc_area_required: "trade_input", grc_audience_required: "trade_input", grc_bad_audit: "trade_input", grc_bad_control: "trade_input", grc_bad_finding: "trade_input", grc_bad_rating: "trade_input", grc_bad_risk: "trade_input", grc_bad_sample: "trade_input", grc_evidence_required: "trade_input", grc_owner_required: "trade_input", grc_residual_above_inherent: "trade_input", grc_result_vs_sample: "trade_input", grc_review_date: "trade_input", qe_action_date: "trade_input", qe_bad_checklist: "trade_input", qe_bad_hours: "trade_input", qe_bad_incident: "trade_input", qe_bad_inspection: "trade_input", qe_bad_nc: "trade_input", qe_bad_requirement: "trade_input", qe_bad_validity: "trade_input", qe_owner_required: "trade_input", tre_assumptions_required: "trade_input", tre_bad_account: "trade_input", tre_bad_callback: "trade_input", tre_bad_currency: "trade_input", tre_bad_item: "trade_input", tre_bad_scope: "trade_input",
  // drive and files
  read_only_folder: "readonly_folder", read_only: "readonly_folder", shared_read_only: "readonly_folder", read_only_mode: "readonly_org",
  version_conflict: "version_conflict", folder_invalid: "folder_invalid", path_invalid: "path_invalid", path_traversal: "path_invalid", invalid_dir: "path_invalid",
  too_large: "too_large", file_too_large: "too_large", upload_too_large: "too_large", package_too_large: "too_large", code_too_large: "too_large", image_too_large: "too_large", max_upload_bytes: "too_large",
  quota: "quota", quota_exceeded: "quota", plan_limit: "plan_limit", person_quota_reached: "person_quota", desk_rate_limited: "desk_rate",
  // requests between departments
  xreq_title: "xreq_form", xreq_field_required: "xreq_form", xreq_field_label: "xreq_form", xreq_field_kind: "xreq_form", xreq_field_dup: "xreq_form", xreq_too_many_fields: "xreq_form", xreq_too_many_types: "xreq_form", xreq_answer_long: "xreq_form", xreq_turnaround: "xreq_form",
  xreq_no_attachments: "xreq_attachment", xreq_too_many_attachments: "xreq_attachment", xreq_attachment_missing: "xreq_attachment", xreq_attachment_other_office: "xreq_attachment", xreq_attachment_unreadable: "xreq_attachment",
  xreq_same_office: "xreq_same", xreq_already_answered: "xreq_changed", xreq_changed: "xreq_changed", xreq_not_cancellable: "xreq_changed", xreq_reason_required: "xreq_reason",
  unsupported_type: "unsupported_file", unsupported_media_type: "unsupported_file", extension_not_allowed: "unsupported_file", content_type_not_allowed: "unsupported_file", not_text: "unsupported_file", image_unsupported: "unsupported_file",
  content_mismatch: "content_mismatch", upload_invalid: "upload_failed", upload_interrupted: "upload_failed", too_many_files: "too_many_files",
  protected_folder: "protected", root_not_allowed: "protected", duplicate_path: "duplicate", name_taken: "name_taken", name_invalid: "name_invalid", name_immutable: "name_invalid",
  empty_file: "empty_file", empty_response: "empty_file", drive_error: "drive_unavailable", drive_unavailable: "drive_unavailable", shares_unavailable: "drive_unavailable", already_shared: "already_shared",
  // file edits and comments
  edit_not_found: "edit_missing", edit_ambiguous: "edit_ambiguous", edit_count_mismatch: "edit_failed", edit_invalid_result: "edit_failed",
  anchor_not_in_text: "anchor_lost", anchor_lost: "anchor_lost", change_already_requested: "change_requested", already_resolved: "already_resolved",
  not_anchorable: "no_anchor", no_anchor: "no_anchor", invalid_comment: "comment_invalid", too_many_comments: "too_many_comments",
  // company structure: kinds of person, secondary departments, project teams, shared services
  sponsor_required: "struct_sponsor", sponsor_self: "struct_sponsor", sponsor_unknown: "struct_sponsor", sponsor_internal: "struct_sponsor",
  end_required: "struct_end", end_past: "struct_end", end_far: "struct_end", end_invalid: "struct_end", invalid_date: "struct_end",
  kind_invalid: "struct_form", company_long: "struct_form", user_required: "struct_form", role_invalid: "struct_form", title_long: "struct_form", name_required: "struct_form",
  note_empty: "struct_form", affiliation_required: "struct_form", office_invalid: "struct_form",
  admin_not_guest: "struct_admin_guest", guest_cannot_lead: "struct_guest", affiliation_general: "struct_affiliation", affiliation_primary: "struct_affiliation",
  last_lead: "struct_last_lead", team_ended: "struct_team_ended", too_many_agents: "struct_team_full", too_many_members: "struct_team_full",
  user_unknown: "struct_user", not_agent_owner: "struct_agent_owner",
  // approvals
  approval_mismatch: "approval_changed", approval_required: "approval_required", decision_invalid: "bad_state", invalid_decision: "bad_state", not_pending: "already_resolved",
  not_decider: "not_decider", expired: "expired", superseded: "superseded", inputs_changed: "inputs_changed", risk_exceeds_grant: "risk_exceeds",
  // budget, kill switch, controls
  budget_exceeded: "budget", call_budget_exceeded: "budget", budget_above_ceiling: "budget_ceiling", kill_switch_active: "kill_switch", agent_paused: "agent_paused", office_stopped: "office_stopped", args_schema_invalid: "args_schema", output_schema_invalid: "output_schema", mcp_tool_not_read: "mcp_tool_not_read",
  outside_operating_hours: "off_hours", controls_unavailable: "controls_unavailable", rehearsal_mode: "rehearsal", provider_no_balance: "no_balance",
  // the model call (contract of 2026-11-29)
  department_model_unavailable: "department_model", department_without_model: "department_without_model",
  provider_auth: "provider_auth", provider_model_not_found: "provider_model_not_found", no_allowed_provider: "no_allowed_provider", provider_rate_limited: "provider_rate_limited",
  provider_unavailable: "provider_unavailable", all_providers_failed: "provider_unavailable", provider_content_blocked: "provider_content_blocked", model_timeout: "model_timeout", model_bad_output: "model_bad_output",
 
  // on-premise license
  license_read_only: "license_read_only", license_bad_signature: "license_bad", license_unknown_key: "license_bad", license_malformed: "license_bad", license_invalid: "license_bad",
  license_other_install: "license_other_install", license_older: "license_older", license_not_needed: "license_not_needed",
  // data protection, holdings, entry channels
  zero_retention_unavailable: "zero_retention", region_blocked: "region_blocked", data_key_revoked: "data_key_revoked", key_service_unavailable: "data_key_revoked",
  byok_not_enabled: "byok_state", byok_conflict: "byok_state", unknown_key_service: "byok_state", holding_code_invalid: "holding_code", holding_already_member: "holding_member",
  holding_not_director: "holding_director", channel_sponsor_gone: "channel_sponsor", channel_limit_reached: "channel_limit", origin_not_allowed: "origin_blocked",
  insufficient_coins: "no_coins", already_owned: "owned", not_owned: "not_owned", layout_conflict: "layout_conflict",
  // goals, watchdog, projects
  cascade_changed: "cascade_changed", cascade_hidden: "cascade_changed", skip_blocks_result: "skip_blocked", skip_needs_confirm: "skip_confirm",
  cycle: "plan_cycle", dangling_dependency: "plan_cycle", empty_title: "plan_invalid", planner_invalid: "plan_invalid", no_nodes: "plan_invalid", invalid_output: "plan_invalid",
  no_agent: "no_agent", no_agents: "no_agent", agent_required: "no_agent", unknown_agent: "no_agent", no_runtime: "runtime_unavailable", runtime_unavailable: "runtime_unavailable",
  invalid_state: "bad_state", unknown_action: "bad_state", level_invalid: "bad_state", invalid_status: "bad_state", already_active: "bad_state", already_current: "bad_state", not_active: "bad_state",
  // skills and templates
  skill_unavailable: "skill_unavailable", skill_not_available: "skill_unavailable", stale_review: "stale_review", cannot_restore: "cannot_restore",
  skill_md_missing: "skill_package", frontmatter_invalid: "skill_package", frontmatter_missing: "skill_package", frontmatter_unclosed: "skill_package", zip_bomb: "skill_package", too_many_allowed_tools: "skill_package",
  tests_unavailable: "skill_tests", too_many_cases: "skill_tests", case_prompt_required: "skill_tests", case_prompt_too_long: "skill_tests", case_title_too_long: "skill_tests", case_expect_too_long: "skill_tests",
  template_invalid: "template_invalid",
  // positions: a full position and the limits of a position
  position_full: "position_full", capacity_below_occupants: "capacity_below", limits_only_down: "limits_only_down", lower_only: "lower_only", agent_edit_forbidden: "agent_edit_forbidden",
  // evidence for raising autonomy
  not_independent: "not_independent", rubber_stamp: "rubber_stamp", not_decided: "not_decided", system_decision: "not_decided", already_a_case: "already_a_case",
  // department calendar (cycles)
  cycles_no_zone: "cycles_no_zone", cycles_bad_country: "cycles_bad_place", cycles_bad_region: "cycles_bad_place", cycles_bad_zone: "cycles_bad_place", cycles_bad_profession: "cycles_bad_place", cycles_bad_extra: "cycles_bad_extra", cycles_no_event: "cycles_no_event", cycles_no_task: "cycles_no_event", cycles_not_active: "cycles_no_event", cycles_bad_agent: "cycles_bad_agent", cycles_too_many: "cycles_too_many", cycles_bad_hour: "cycles_invalid", cycles_bad_instruction: "cycles_invalid", cycles_bad_offset: "cycles_invalid",
  // offices and people
  dept_not_in_wave: "dept_not_in_wave", data_policy_blocked: "data_policy_blocked", pilot_access: "pilot_access", pilot_owner_only: "pilot_owner_only", pilot_confirm_name: "pilot_confirm_name", pilot_delete_blocked: "pilot_delete_blocked",   agent_other_office: "other_office", office_forbidden: "office_forbidden", not_in_office: "other_office", office_unavailable: "office_unavailable", same_office: "other_office", office_immutable: "other_office",
  admin_required: "forbidden_admin", humans_only: "forbidden_admin", person_denied: "forbidden_admin", person_no_access: "forbidden_admin", no_access: "forbidden_admin",
  customer_isolation: "customer_isolation", customer_scope_unknown: "customer_isolation", customer_unavailable: "customer_isolation", resource_out_of_scope: "out_of_scope", outside_scope: "out_of_scope", moves_out_of_scope: "out_of_scope",
  // connections, data, web
  credential_required: "credential_required", connection_unavailable: "connection_unavailable", reauth_required: "reauth", env_binding_missing: "env_binding_missing", scope_not_granted: "scope_not_granted", tool_not_granted: "scope_not_granted", not_granted: "scope_not_granted",
  not_configured: "not_configured", db_not_configured: "not_configured", vendor_integrations_disabled: "integration_off", tool_disabled: "integration_off",
  wh_not_configured: "not_configured", wh_unreachable: "db_unreachable", wh_query_failed: "sql_invalid",
  db_unreachable: "db_unreachable", db_host_not_found: "db_unreachable", db_tls_failed: "db_unreachable", unreachable: "db_unreachable",
  connector_oauth_unsupported: "connector_oauth_unsupported", connector_offline: "connector_offline", connector_not_allowed: "connector_not_allowed", connector_unreachable: "connector_unreachable", connector_timeout: "connector_timeout", connector_no_answer: "connector_timeout", connector_unknown: "connector_unknown", connector_limit: "connector_limit",
  address_not_allowed: "address_blocked", db_address_not_allowed: "address_blocked", insecure_redirect: "address_blocked",
  db_not_found: "db_not_found", db_read_only_not_enforced: "db_write", sql_not_read_only: "db_write", sql_forbidden_function: "db_write", sql_schema_not_allowed: "db_write",
  sql_empty: "sql_invalid", sql_invalid: "sql_invalid", sql_multiple_statements: "sql_invalid", sql_too_long: "sql_invalid", sql_timeout: "sql_timeout", source_alias_required: "sql_invalid",
  web_page_not_data: "web_not_data", fetch_failed: "fetch_failed", http_status: "fetch_failed", too_many_redirects: "fetch_failed", redirect_invalid: "fetch_failed", network: "fetch_failed",
  encryption_unavailable: "vault_unavailable", vault_required: "vault_unavailable", header_unavailable: "vault_unavailable", slack_auth_failed: "slack_auth", oauth_failed: "oauth_failed", provider_error: "provider_error",
  secret_detected: "secret_detected", memory_unavailable: "memory_unavailable", execution_record_unavailable: "memory_unavailable",
  // data protection, ERP profiles, triggers
  dlp_blocked: "dlp_blocked", erp_tool_not_read: "erp_tool_not_read", no_erp_profile: "no_erp_profile",
  // code execution, documents, images
  code_execution_disabled: "code_disabled", sandbox_unavailable: "code_disabled", auto_run_not_allowed: "code_disabled", code_tool_not_granted: "code_disabled", code_invalid: "code_invalid", code_daily_limit: "code_limit",
  pdf_invalid: "pdf_unreadable", pdf_encrypted: "pdf_unreadable", pdf_pages_invalid: "pdf_unreadable", pdf_too_large: "too_large", pdf_busy: "pdf_busy", pdf_timeout: "pdf_busy", render_failed: "pdf_busy", render_unavailable: "pdf_busy", image_invalid: "image_invalid",
  // billing, meetings, sign in
  billing_unavailable: "billing_unavailable", not_paid: "not_paid", same_plan: "same_plan", no_subscription: "no_subscription", foreign_subscription: "forbidden_admin",
  blocked: "calendar_blocked", invalid_credentials: "bad_credentials", mock: "demo",
};

const STATUS_KIND: Array<[(s: number) => boolean, ErrKind]> = [
  [(s) => s === 401, "session"], [(s) => s === 403, "forbidden"], [(s) => s === 404 || s === 410, "notfound"], [(s) => s === 408, "timeout"],
  [(s) => s === 409, "conflict"], [(s) => s === 413, "toolarge"], [(s) => s === 415, "unsupported"], [(s) => s === 423, "locked"], [(s) => s === 429, "ratelimit"],
  [(s) => s === 402, "limit"], [(s) => s === 400 || s === 422, "invalid"], [(s) => s === 405 || s === 501 || s === 502 || s === 503 || s === 504, "unavailable"],
  [(s) => s >= 500, "server"],
];

const NETWORK_RE = /failed to fetch|networkerror|network request failed|load failed|fetch failed|the internet connection|err_internet|econnrefused|err_network/i;

const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object";

/** Everything the translator can learn from a caught value. */
export function errorFacts(err: unknown): ErrFacts {
  const f: ErrFacts = { status: 0, code: "", ref: "", network: false, timeout: false };
  let message = "";
  if (typeof err === "string") message = err;
  if (isObj(err)) {
    if (typeof err.status === "number") f.status = err.status;
    if (typeof err.code === "string") f.code = err.code;
    if (typeof err.ref === "string") f.ref = err.ref;
    if (typeof err.message === "string") message = err.message;
    const name = typeof err.name === "string" ? err.name : "";
    if (name === "AbortError" || name === "TimeoutError") f.timeout = true;
    if (name === "TypeError" && NETWORK_RE.test(message)) f.network = true;
    const params = isObj(err.body) && isObj(err.body.params) ? Object.entries(err.body.params).filter((e): e is [string, string] => typeof e[1] === "string") : [];
    if (params.length) f.params = Object.fromEntries(params);
    // the body of a failed call, when a screen hands it over as is: {error, code, message, ref}
    if (isObj(err.error) && typeof err.error.code === "string" && !f.code) f.code = err.error.code;
  }
  if (/not available in mock mode/i.test(message) || f.code === "mock") { f.code = "mock"; f.status = 0; }
  if (!f.status) {
    const m = /->\s*(\d{3})\b/.exec(message);
    if (m) f.status = Number(m[1]);
  }
  if (!f.code && /^[a-z][a-z0-9_]*$/.test(message)) f.code = message; // the mock throws the bare code
  if (!f.network && NETWORK_RE.test(message) && !f.status) f.network = true;
  if (!f.timeout && /timed? ?out|timeout/i.test(message) && !f.status && !CODE_PHRASE[f.code]) f.timeout = true;
  return f;
}

const part = (kind: ErrKind, titleKey: string, extra: Partial<ErrParts> = {}): ErrParts =>
  ({ kind, titleKey, vars: {}, retry: false, needsRef: false, ...extra });

export function classifyError(err: unknown, ctx: ErrContext = {}): ErrParts {
  const f = errorFacts(err);
  const ref = f.ref || undefined;
  const withRef = (p: ErrParts): ErrParts => (ref ? { ...p, ref } : p);

  if (f.network) return withRef(part("network", "err.network.title", { actionKey: "err.network.action", retry: true }));
  if (f.timeout) return withRef(part("timeout", "err.timeout.title", { actionKey: "err.timeout.action", retry: true }));

  let status = f.status;
  const generic = GENERIC_CODE_STATUS[f.code];
  if (!status && generic) status = generic;

  // a known code says exactly what happened (except the sign-in expiry, which is the same sentence for everything)
  const phrase = CODE_PHRASE[f.code];
  if (phrase && (status !== 401 || phrase.startsWith("provider_"))) {
    if (phrase === "plan_limit") return withRef(part("limit", "err.c.plan_limit", { actionKey: "err.c.plan_limit.action" }));
    if (phrase === "forbidden_admin") return withRef(part("forbidden", "err.forbidden.title", { actionKey: ctx.who ? "err.forbidden.ask" : "err.forbidden.action", vars: ctx.who ? { who: ctx.who } : {} }));
    const retry = status === 409 || status >= 500 || phrase === "pdf_busy" || phrase === "sql_timeout" || phrase === "drive_unavailable" || phrase === "provider_error" || phrase === "provider_rate_limited" || phrase === "provider_unavailable" || phrase === "model_timeout" || phrase === "model_bad_output";
    return withRef(part("code", `err.c.${phrase}`, { retry, ...(f.params ? { vars: f.params } : {}) }));
  }
  if (phrase === "bad_credentials") return withRef(part("code", "err.c.bad_credentials"));

  const hit = STATUS_KIND.find(([test]) => test(status));
  if (hit) {
    const kind = hit[1];
    switch (kind) {
      case "session": return withRef(part(kind, "err.session.title", { actionKey: "err.session.action" }));
      case "forbidden": return withRef(part(kind, "err.forbidden.title", { actionKey: ctx.who ? "err.forbidden.ask" : "err.forbidden.action", vars: ctx.who ? { who: ctx.who } : {} }));
      case "notfound": return withRef(part(kind, "err.notfound.title"));
      case "conflict": return withRef(part(kind, "err.conflict.title", { actionKey: "err.conflict.action", retry: true }));
      case "invalid": return withRef(part(kind, "err.invalid.title", { actionKey: "err.invalid.action" }));
      case "toolarge": return withRef(part(kind, "err.toolarge.title"));
      case "unsupported": return withRef(part(kind, "err.unsupported.title"));
      case "locked": return withRef(part(kind, "err.locked.title"));
      case "ratelimit": return withRef(part(kind, "err.ratelimit.title", { actionKey: "err.ratelimit.action", retry: true }));
      case "limit": return withRef(part(kind, "err.c.plan_limit", { actionKey: "err.c.plan_limit.action" }));
      case "unavailable": return withRef(part(kind, "err.unavailable.title", { actionKey: "err.unavailable.action", retry: true }));
      case "server": return withRef(part(kind, "err.server.title", { actionKey: "err.server.action", retry: true, needsRef: !ref }));
      default: break;
    }
  }
  // nothing known: the screen's own sentence (or the generic one) plus a reference to share, never the raw code
  return withRef(part("unknown", ctx.fallbackKey ?? "err.unknown.title", { actionKey: "err.unknown.action", retry: true, needsRef: !ref }));
}

/** Every phrase id the catalog must define (the test checks them against es/en/pt). */
export const PHRASE_IDS = Array.from(new Set(Object.values(CODE_PHRASE)));

// ---- reasons stored in data ----

export interface ReasonIn {
  code?: string | null;
  ref?: string | null;
  key_source?: string | null;
  text?: string | null;
}

export type ReasonOut =
  | { kind: "key"; key: string; vars: Record<string, string>; ref?: string }
  | { kind: "text"; text: string };

/** Phrase ids that exist only for the reason translator (no HTTP code maps to them). */
export const REASON_PHRASE_IDS = ["provider_auth", "provider_auth_own", "provider_auth_platform", "internal"];

/** Codes whose fault is ours when the key in use is the platform's. */
const PLATFORM_FAULT = new Set(["provider_auth", "provider_no_balance", "provider_model_not_found"]);

/** Contract code -> phrase id, for the codes the runtime and backend send about the model call. */
const CONTRACT: Record<string, string> = {
  provider_auth: "provider_auth", provider_no_balance: "no_balance", provider_model_not_found: "provider_model_not_found",
  no_allowed_provider: "no_allowed_provider", provider_rate_limited: "provider_rate_limited", provider_unavailable: "provider_unavailable",
  all_providers_failed: "provider_unavailable", provider_content_blocked: "provider_content_blocked", model_timeout: "model_timeout",
  model_bad_output: "model_bad_output", department_model_unavailable: "department_model", internal: "internal",
};

/** Text that is an exception, a status line, a service address or a payload: never for a person. */
const TECHNICAL = [
  /runtime \/v1/i, /status\s*[45]\d\d/i, /\{\s*"detail"/, /\{\s*"(?:error|code|message)"/, /Traceback/i, /SQLSTATE/i, /agent-runtime/i,
  /dial tcp/i, /\bEOF\b/, /https?:\/\//i, /\b[A-Za-z]+(?:Error|Exception)\b/, /\bpanic:/i, /context deadline/i,
  /connection (?:refused|reset)/i, /\bengine error\b/i, /\bpq:/, /\bno such host\b/i, /\bnil pointer\b/i, /\bgoroutine\b/i,
  /^\s*Error:\s*.*(?:[{}[\]\/]|\w+_\w+|\w+\.\w+\(|\bstatus\b|\d{3}|:\s)/,
];

export const looksTechnical = (text: string): boolean => TECHNICAL.some((re) => re.test(text));

const cleanKeySource = (s?: string | null) => (s === "platform" || s === "own" ? s : "");

/** The phrase id for a code (`err.c.<id>`), or "" when the code is unknown. */
export function phraseFor(code: string, keySource?: string | null): string {
  const c = (code || "").trim();
  if (!c) return "";
  const ks = cleanKeySource(keySource);
  if (PLATFORM_FAULT.has(c)) {
    if (ks === "platform") return "provider_auth_platform";
    if (c === "provider_auth") return ks === "own" ? "provider_auth_own" : "provider_auth";
  }
  return CONTRACT[c] ?? CODE_PHRASE[c] ?? "";
}

export function reasonParts(r: ReasonIn): ReasonOut {
  const text = (r.text ?? "").trim();
  const ref = (r.ref ?? "").trim();
  const withRef = (key: string): ReasonOut => ({ kind: "key", key, vars: ref ? { ref } : {}, ...(ref ? { ref } : {}) });
  // a bare code that arrived as the text ("provider_auth") is a code, not a sentence
  const bare = /^[a-z][a-z0-9_]*$/.test(text);
  const phrase = phraseFor(r.code || (bare ? text : ""), r.key_source);
  if (phrase && phrase !== "internal") return { kind: "key", key: `err.c.${phrase}`, vars: {}, ...(ref ? { ref } : {}) };
  if (phrase !== "internal" && text && !bare && !looksTechnical(text)) return { kind: "text", text };
  return withRef("err.c.internal");
}
