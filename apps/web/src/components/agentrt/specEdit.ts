/** Pure helpers the agent builder uses to edit an AgentSpec (kept apart so tests can call them). */
import type { AgentCatalog, AgentSpec, ToolRisk, WriteMode } from '@/api/agentrt';

/** Family prefixes the server knows, with their risk (fallback when the catalogue is older). */
export const DEFAULT_FAMILIES: Record<string, ToolRisk> = {
  'deployment:': 'read',
  'rag:': 'read',
  'ask_data:': 'read',
  'saved_query:': 'read',
  'agent:': 'write',
};

/** Risk class of a tool name: a built-in from the catalogue, else its family's. */
export function toolRisk(name: string, catalog: AgentCatalog | undefined): ToolRisk {
  const builtin = catalog?.tools.find((t) => t.name === name);
  if (builtin) return builtin.risk;
  const families = catalog?.families ?? DEFAULT_FAMILIES;
  const fam = Object.keys(families).find((f) => name.startsWith(f));
  return fam ? (families[fam] as ToolRisk) : 'write';
}

/** Approval modes a person may pick for a tool of this risk (destructive is never automatic; read is automatic by default). */
export function overrideModes(risk: ToolRisk): WriteMode[] {
  if (risk === 'destructive') return ['approve', 'deny'];
  if (risk === 'read') return ['approve', 'deny'];
  return ['auto', 'approve', 'deny'];
}

export function toggleTool(spec: AgentSpec, name: string): AgentSpec {
  const has = spec.tools.includes(name);
  const tools = has ? spec.tools.filter((t) => t !== name) : [...spec.tools, name].sort();
  let approval = spec.approval;
  if (has && approval?.overrides && name in approval.overrides) {
    const overrides = { ...approval.overrides };
    delete overrides[name];
    approval = { ...approval, overrides };
  }
  return { ...spec, tools, approval };
}

/** Set (or clear, with `null`) the approval override of one tool. */
export function setOverride(spec: AgentSpec, name: string, mode: WriteMode | null): AgentSpec {
  const overrides: Record<string, WriteMode> = { ...(spec.approval?.overrides ?? {}) };
  if (mode === null) delete overrides[name];
  else overrides[name] = mode;
  return { ...spec, approval: { ...(spec.approval ?? {}), overrides } };
}

/** Patterns typed one per line -> the `deny` list. */
export function parseDeny(text: string): string[] {
  return [...new Set(text.split('\n').map((s) => s.trim()).filter(Boolean))];
}

/** A minimal spec for a new agent. */
export function minimalSpec(instructions: string): AgentSpec {
  return { instructions, tools: [] };
}

/** Whether a value looks like an AgentSpec (enough for the JSON editor to hand it to the form). */
export function isSpecLike(value: unknown): value is AgentSpec {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const v = value as Record<string, unknown>;
  return typeof v.instructions === 'string' && (v.tools === undefined || Array.isArray(v.tools));
}

/** The spec from the JSON editor, with `tools` defaulted. */
export function fromJson(value: AgentSpec): AgentSpec {
  return { ...value, tools: Array.isArray(value.tools) ? value.tools : [] };
}
