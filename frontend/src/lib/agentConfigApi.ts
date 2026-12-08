import { call } from "./api";
import { MOCK } from "./config";
import type { ConfigSource } from "./agentSheetLogic";

/** Contract: backend/internal/api/agent_config.go (GET /agents/{id}/config, read only). Every setting of an agent with
 *  its value, where it comes from and whether the person asking may change it. The server decides; the sheet presents. */

export interface ConfigSetting<V = unknown> {
  value: V;
  source: ConfigSource;
  source_name?: string;
  inherited: boolean;
  editable_by_you: boolean;
  /** A department leader may only lower it (autonomy level, spend cap). */
  lower_only?: boolean;
  /** The value is the agent's own and there is an inherited one to go back to («Volver al valor del puesto»). */
  can_reset?: boolean;
  /** Where «Volver» goes back to: puesto, departamento, empresa or especialidad. */
  reset_to?: string;
}
export interface ConfigItem {
  id?: string; name: string; access?: string; source: ConfigSource; source_name?: string; inherited: boolean; editable_by_you: boolean;
}
export interface SpendValue { monthly_usd: number; spent_usd: number; department_limit_usd: number }
export interface LevelValue { level: string; ceiling: string }
export interface ResponsibleValue { kind: "person" | "office"; id: string; name: string }

export interface AgentConfig {
  agent_id: string;
  name: string;
  /** The title of the factory template (read only). */
  specialty: string;
  office_id: string;
  viewer_level: "direction" | "leader";
  /** The agent belongs to a private department the person administers without being in it: no memory, no chats. */
  content_sealed?: boolean;
  settings: {
    instructions: ConfigSetting<string>;
    tone: ConfigSetting<string>;
    creativity: ConfigSetting<string>;
    autonomy_level?: ConfigSetting<LevelValue>;
    autonomy_ceiling?: ConfigSetting<string>;
    permission_exceptions?: ConfigSetting<{ category: string; mode: string }[]>;
    spend_cap?: ConfigSetting<SpendValue>;
    skills?: ConfigSetting<ConfigItem[]>;
    folders?: ConfigSetting<ConfigItem[]>;
    connections?: ConfigSetting<ConfigItem[]>;
    position?: ConfigSetting<{ id: string; name: string } | null>;
    offices: ConfigSetting<{ base_office: { id: string; name: string }; offices: unknown[]; enabled?: boolean }>;
    responsible: ConfigSetting<ResponsibleValue>;
    house_rules?: ConfigSetting<{ approval_amount_usd: number; always_approve: string[] }>;
  };
}

const enc = encodeURIComponent;

/** Demo data (npm run dev:mock): a Legal assistant that follows its position and specialty, with a spend cap of its own. */
function mockConfig(id: string): AgentConfig {
  return {
    agent_id: id, name: id, specialty: "Abogado", office_id: "d-legal", viewer_level: "direction",
    settings: {
      instructions: { value: "", source: "especialidad", source_name: "Abogado", inherited: true, editable_by_you: true },
      tone: { value: "neutral", source: "empresa", inherited: true, editable_by_you: true },
      creativity: { value: "medium", source: "especialidad", source_name: "Abogado", inherited: true, editable_by_you: true },
      autonomy_level: { value: { level: "important", ceiling: "rules" }, source: "especialidad", source_name: "Abogado", inherited: true, editable_by_you: true },
      autonomy_ceiling: { value: "rules", source: "especialidad", source_name: "Abogado", inherited: true, editable_by_you: false },
      permission_exceptions: { value: [], source: "especialidad", source_name: "Abogado", inherited: true, editable_by_you: true },
      spend_cap: { value: { monthly_usd: 25, spent_usd: 4.2, department_limit_usd: 200 }, source: "agente", inherited: false, editable_by_you: true },
      skills: {
        value: [
          { id: "sk-1", name: "revisar-contrato", source: "especialidad", source_name: "Abogado", inherited: true, editable_by_you: false },
          { id: "sk-2", name: "cierre-mensual", source: "puesto", source_name: "Asistente jurídico", inherited: true, editable_by_you: false },
          { id: "sk-3", name: "resumen-de-caso", source: "agente", inherited: false, editable_by_you: true },
        ],
        source: "agente", inherited: false, editable_by_you: true,
      },
      folders: {
        value: [
          { name: "/Legal", access: "edit", source: "departamento", source_name: "Legal", inherited: true, editable_by_you: false },
          { name: "/Shared/Plantillas", access: "read", source: "puesto", source_name: "Asistente jurídico", inherited: true, editable_by_you: false },
        ],
        source: "puesto", source_name: "Asistente jurídico", inherited: true, editable_by_you: true,
      },
      connections: { value: [], source: "agente", inherited: false, editable_by_you: true },
      position: { value: { id: "pos-1", name: "Asistente jurídico" }, source: "agente", inherited: false, editable_by_you: true },
      offices: { value: { base_office: { id: "d-legal", name: "Legal" }, offices: [] }, source: "agente", inherited: false, editable_by_you: true },
      responsible: { value: { kind: "office", id: "d-legal", name: "Ana Pérez" }, source: "departamento", source_name: "Legal", inherited: true, editable_by_you: true },
      house_rules: { value: { approval_amount_usd: 500, always_approve: ["pagos", "contratos"] }, source: "empresa", inherited: true, editable_by_you: false },
    },
  };
}

/** The settings that can be the agent's own value and go back to what they inherit. */
export type OverrideSetting = "autonomy_level" | "tone";

export const agentConfigApi = {
  /** «Volver al valor del puesto»: removes the own value of a setting; the agent gets what it inherits. */
  resetOverride: (id: string, setting: OverrideSetting): Promise<unknown> =>
    (MOCK ? Promise.resolve({ agent_id: id, setting }) : call("DELETE", `/agents/${enc(id)}/overrides/${enc(setting)}`)),
  get: (id: string): Promise<AgentConfig> => (MOCK ? Promise.resolve(mockConfig(id)) : call("GET", `/agents/${enc(id)}/config`)),
  /** The only place of the sheet that edits the monthly spend cap (0 = no cap of its own: the department or company one applies). */
  setSpendCap: (id: string, monthlyUsd: number): Promise<unknown> =>
    (MOCK ? Promise.resolve({ agent_id: id, monthly_budget_usd: monthlyUsd }) : call("PUT", `/agents/${enc(id)}/budget`, { monthly_budget_usd: monthlyUsd })),
};
