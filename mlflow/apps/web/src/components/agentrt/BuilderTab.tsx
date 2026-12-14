/**
 * Builder tab of an agent: the spec as a form or as JSON (toggle), saved as a new immutable version.
 *
 * The form and the JSON editor edit the same spec object: switching to JSON prints it, switching back
 * parses it (an invalid JSON keeps you in the editor with the parse error). The server normalises and
 * validates on save; a coded 422 (`agent_spec_invalid` with field/problem) is shown as a sentence.
 */
import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BookOpen } from 'lucide-react';
import {
  agentApi,
  GUARDRAIL_ACTIONS,
  GUARDRAIL_RULES_INPUT,
  GUARDRAIL_RULES_OUTPUT,
  PII_KINDS,
  type Agent,
  type AgentCatalog,
  type AgentGuardrails,
  type AgentLimits,
  type AgentSpec,
  type CatalogResource,
  type GuardrailAction,
  type GuardrailRule,
  type GuardrailRuleConfig,
  type PiiKind,
  type WriteMode,
} from '@/api/agentrt';
import { genaiApi, type PromptVersion } from '@/api/genai';
import { Dialog } from '@/components/Dialog';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { prettySpec } from './lineDiff';
import { ErrorLine, Field, RiskPill } from './shipCommon';
import { inputCls, monoCls, useShipT } from './shipHelpers';
import { fromJson, isSpecLike, overrideModes, parseDeny, setOverride, toggleTool, toolRisk } from './specEdit';

const LIMIT_KEYS: { key: keyof AgentLimits; help: HelpId; min: number; max: number }[] = [
  { key: 'max_steps', help: 'workspace.agentShipLimitSteps', min: 1, max: 500 },
  { key: 'max_tool_calls', help: 'workspace.agentShipLimitToolCalls', min: 0, max: 500 },
  { key: 'max_write_calls', help: 'workspace.agentShipLimitWriteCalls', min: 0, max: 100 },
  { key: 'timeout_s', help: 'workspace.agentShipLimitTimeout', min: 10, max: 86400 },
  { key: 'max_tokens', help: 'workspace.agentShipLimitTokens', min: 1000, max: 5000000 },
];

const RULE_HELP: Record<GuardrailRule, HelpId> = {
  pii: 'workspace.agentShipGuardPii',
  toxicity: 'workspace.agentShipGuardToxicity',
  jailbreak: 'workspace.agentShipGuardJailbreak',
  json_schema: 'workspace.agentShipGuardJsonSchema',
};

const DEFAULT_PII: PiiKind[] = ['email', 'phone', 'card', 'iban', 'ssn', 'secret'];

interface FamilyGroup {
  key: 'deployments' | 'rag_pipelines' | 'data_sources' | 'saved_queries' | 'agents';
  help: HelpId;
}

const FAMILY_GROUPS: FamilyGroup[] = [
  { key: 'deployments', help: 'workspace.agentShipToolsDeployments' },
  { key: 'rag_pipelines', help: 'workspace.agentShipToolsRag' },
  { key: 'data_sources', help: 'workspace.agentShipToolsData' },
  { key: 'saved_queries', help: 'workspace.agentShipToolsSavedQueries' },
  { key: 'agents', help: 'workspace.agentShipToolsAgents' },
];

// ------------------------------------------------------------------ prompt picker

function promptText(v: PromptVersion): string {
  if (v.template) return v.template;
  return (v.messages ?? []).map((m) => (m.role === 'system' ? m.content : `${m.role}: ${m.content}`)).join('\n\n');
}

export function PromptPicker({
  wsId,
  open,
  onClose,
  onPick,
}: {
  wsId: string;
  open: boolean;
  onClose: () => void;
  onPick: (text: string) => void;
}) {
  const tt = useShipT();
  const [promptId, setPromptId] = useState('');
  const [version, setVersion] = useState<number | null>(null);
  const prompts = useQuery({ queryKey: ['genai', 'prompts', wsId], queryFn: () => genaiApi.prompts(wsId), enabled: open });
  const detail = useQuery({
    queryKey: ['genai', 'prompt', promptId],
    queryFn: () => genaiApi.prompt(promptId),
    enabled: open && !!promptId,
  });
  const chosen = version ?? detail.data?.latest_version ?? null;
  const body = useQuery({
    queryKey: ['genai', 'prompt', promptId, 'version', chosen],
    queryFn: () => genaiApi.version(promptId, chosen as number),
    enabled: open && !!promptId && chosen != null,
  });
  const text = body.data ? promptText(body.data) : '';
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={tt('builder.prompt.title')}
      size="lg"
      footer={
        <button
          type="button"
          className="btn-primary"
          disabled={!text}
          onClick={() => {
            onPick(text);
            onClose();
          }}
        >
          {tt('builder.prompt.use')}
        </button>
      }
    >
      <div className="space-y-3">
        <p className="hint">{tt('builder.prompt.advisory')}</p>
        <Field label={tt('builder.prompt.prompt')} htmlFor="agent-prompt-pick" help="workspace.agentShipPromptPicker">
          <select
            id="agent-prompt-pick"
            className={inputCls}
            value={promptId}
            onChange={(e) => {
              setPromptId(e.target.value);
              setVersion(null);
            }}
          >
            <option value="">{tt('builder.prompt.choose')}</option>
            {(prompts.data ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </Field>
        {prompts.data && prompts.data.length === 0 ? <p className="hint">{tt('builder.prompt.none')}</p> : null}
        {detail.data ? (
          <Field label={tt('builder.prompt.version')} htmlFor="agent-prompt-version" help="workspace.agentVersion">
            <select
              id="agent-prompt-version"
              className={inputCls}
              value={chosen ?? ''}
              onChange={(e) => setVersion(Number(e.target.value))}
            >
              {detail.data.versions.map((v) => (
                <option key={v.version} value={v.version}>
                  {tt('common.versionN', { version: v.version })}
                  {v.commit_message ? ` · ${v.commit_message}` : ''}
                </option>
              ))}
            </select>
          </Field>
        ) : null}
        {text ? (
          <pre
            data-i18n-ignore
            className="max-h-64 overflow-auto whitespace-pre-wrap rounded bg-ink-50 p-2 text-[12px] dark:bg-ink-950"
          >
            {text}
          </pre>
        ) : null}
        <ErrorLine error={prompts.error ?? detail.error ?? body.error} />
      </div>
    </Dialog>
  );
}

// ------------------------------------------------------------------ JSON text field

/** A JSON object typed by a person: applies valid values, shows the parse error otherwise. */
function JsonObjectField({
  id,
  label,
  help,
  value,
  onChange,
  onValidity,
  disabled,
}: {
  id: string;
  label: string;
  help: HelpId;
  value: Record<string, unknown> | null | undefined;
  onChange: (v: Record<string, unknown> | null) => void;
  onValidity: (id: string, ok: boolean) => void;
  disabled?: boolean;
}) {
  const tt = useShipT();
  const [text, setText] = useState(value ? JSON.stringify(value, null, 2) : '');
  const [bad, setBad] = useState(false);
  return (
    <Field label={label} htmlFor={id} help={help}>
      <textarea
        id={id}
        className={`${monoCls} min-h-[5rem]`}
        value={text}
        disabled={disabled}
        spellCheck={false}
        onChange={(e) => {
          const next = e.target.value;
          setText(next);
          if (!next.trim()) {
            setBad(false);
            onValidity(id, true);
            onChange(null);
            return;
          }
          try {
            const parsed = JSON.parse(next) as unknown;
            const ok = !!parsed && typeof parsed === 'object' && !Array.isArray(parsed);
            setBad(!ok);
            onValidity(id, ok);
            if (ok) onChange(parsed as Record<string, unknown>);
          } catch {
            setBad(true);
            onValidity(id, false);
          }
        }}
      />
      {bad ? (
        <p role="alert" className="text-[12px] text-red-600 dark:text-red-400">
          {tt('builder.jsonObjectInvalid')}
        </p>
      ) : null}
    </Field>
  );
}

// ------------------------------------------------------------------ guardrails

function GuardrailsEditor({
  value,
  onChange,
  disabled,
  onValidity,
}: {
  value: AgentGuardrails | undefined;
  onChange: (v: AgentGuardrails | undefined) => void;
  disabled: boolean;
  onValidity: (id: string, ok: boolean) => void;
}) {
  const tt = useShipT();
  const g: AgentGuardrails = value ?? {};
  const rule = (dir: 'input' | 'output', r: GuardrailRule): GuardrailRuleConfig =>
    ((g[dir] ?? {}) as Record<string, GuardrailRuleConfig>)[r] ?? {};
  const update = (dir: 'input' | 'output', r: GuardrailRule, patch: Partial<GuardrailRuleConfig>) => {
    const sec = { ...((g[dir] ?? {}) as Record<string, GuardrailRuleConfig>) };
    const merged: GuardrailRuleConfig = { ...(sec[r] ?? {}), ...patch };
    if (merged.action === 'off' || !merged.action) {
      delete sec[r];
    } else {
      if (r === 'pii' && !merged.kinds?.length) merged.kinds = DEFAULT_PII;
      if ((r === 'toxicity' || r === 'jailbreak') && merged.threshold == null) merged.threshold = 0.6;
      sec[r] = merged;
    }
    const next = { ...g, [dir]: sec } as AgentGuardrails;
    const anyOn = Object.keys(next.input ?? {}).length > 0 || Object.keys(next.output ?? {}).length > 0;
    onChange(anyOn ? next : g.llm_judge ? { llm_judge: g.llm_judge } : undefined);
  };
  const renderRule = (dir: 'input' | 'output', r: GuardrailRule) => {
    const cfg = rule(dir, r);
    const action = cfg.action ?? 'off';
    const id = `guard-${dir}-${r}`;
    return (
      <div key={id} className="space-y-2 rounded-md border border-ink-200 p-2 dark:border-ink-700">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[10rem]">
            <Field label={tt(`builder.guard.rule.${r}`)} htmlFor={id} help={RULE_HELP[r]}>
              <select
                id={id}
                className={inputCls}
                value={action}
                disabled={disabled}
                onChange={(e) => update(dir, r, { action: e.target.value as GuardrailAction })}
              >
                {GUARDRAIL_ACTIONS[r].map((a) => (
                  <option key={a} value={a}>
                    {tt(`builder.guard.action.${a}`)}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          {(r === 'toxicity' || r === 'jailbreak') && action !== 'off' ? (
            <div className="w-28">
              <Field label={tt('builder.guard.threshold')} htmlFor={`${id}-th`} help="workspace.agentShipGuardThreshold">
                <input
                  id={`${id}-th`}
                  type="number"
                  min={0.05}
                  max={1}
                  step={0.05}
                  className={inputCls}
                  disabled={disabled}
                  value={cfg.threshold ?? 0.6}
                  onChange={(e) => update(dir, r, { threshold: Number(e.target.value) })}
                />
              </Field>
            </div>
          ) : null}
        </div>
        {r === 'pii' && action !== 'off' ? (
          <fieldset>
            <legend className="flex items-center gap-1 text-[12px] font-medium">
              {tt('builder.guard.piiKinds')} <HelpTip id="workspace.agentShipPiiKinds" />
            </legend>
            <div className="mt-1 flex flex-wrap gap-3">
              {PII_KINDS.map((k) => {
                const kinds = cfg.kinds ?? DEFAULT_PII;
                return (
                  <label key={k} className="flex items-center gap-1 text-[12px]">
                    <input
                      type="checkbox"
                      disabled={disabled}
                      checked={kinds.includes(k)}
                      onChange={() => {
                        const next = kinds.includes(k) ? kinds.filter((x) => x !== k) : [...kinds, k];
                        if (next.length) update(dir, r, { kinds: next });
                      }}
                    />
                    {tt(`builder.guard.pii.${k}`)}
                  </label>
                );
              })}
            </div>
          </fieldset>
        ) : null}
        {r === 'json_schema' && action !== 'off' ? (
          <JsonObjectField
            id={`${id}-schema`}
            label={tt('builder.guard.schema')}
            help="workspace.agentShipOutputSchema"
            value={cfg.schema ?? null}
            disabled={disabled}
            onValidity={onValidity}
            onChange={(schema) => update(dir, r, { schema })}
          />
        ) : null}
      </div>
    );
  };
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <div className="space-y-2">
        <h4 className="flex items-center gap-1 text-[12.5px] font-semibold">
          {tt('builder.guard.input')} <HelpTip id="workspace.agentShipGuardInput" />
        </h4>
        {GUARDRAIL_RULES_INPUT.map((r) => renderRule('input', r))}
      </div>
      <div className="space-y-2">
        <h4 className="flex items-center gap-1 text-[12.5px] font-semibold">
          {tt('builder.guard.output')} <HelpTip id="workspace.agentShipGuardOutput" />
        </h4>
        {GUARDRAIL_RULES_OUTPUT.map((r) => renderRule('output', r))}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ tools picker

function ToolRow({
  name,
  label,
  description,
  spec,
  catalog,
  disabled,
  onChange,
}: {
  name: string;
  label: string;
  description?: string;
  spec: AgentSpec;
  catalog: AgentCatalog | undefined;
  disabled: boolean;
  onChange: (s: AgentSpec) => void;
}) {
  const tt = useShipT();
  const risk = toolRisk(name, catalog);
  const on = spec.tools.includes(name);
  const override = spec.approval?.overrides?.[name] ?? '';
  const id = `tool-${name.replace(/[^A-Za-z0-9_-]/g, '_')}`;
  return (
    <li className="flex flex-wrap items-start gap-2 py-1 text-[13px]">
      <input id={id} type="checkbox" checked={on} disabled={disabled} onChange={() => onChange(toggleTool(spec, name))} />
      <div className="min-w-0 flex-1">
        <label htmlFor={id} className="font-mono text-[12px]">
          {label}
        </label>{' '}
        <RiskPill risk={risk} />
        {description ? <span className="hint block">{description}</span> : null}
      </div>
      {on ? (
        <div className="flex items-center gap-1">
          <select
            aria-label={tt('builder.overrideFor', { tool: name })}
            className={`${inputCls} w-auto`}
            value={override}
            disabled={disabled}
            onChange={(e) => onChange(setOverride(spec, name, (e.target.value || null) as WriteMode | null))}
          >
            <option value="">{tt('builder.override.default')}</option>
            {(['auto', 'approve', 'deny'] as const).map((m) => (
              <option key={m} value={m} disabled={!overrideModes(risk).includes(m)}>
                {tt(`builder.override.${m}`)}
              </option>
            ))}
          </select>
          <HelpTip id="workspace.agentShipOverride" />
        </div>
      ) : null}
    </li>
  );
}

function ToolsPicker({
  spec,
  catalog,
  selfName,
  disabled,
  onChange,
}: {
  spec: AgentSpec;
  catalog: AgentCatalog | undefined;
  selfName?: string;
  disabled: boolean;
  onChange: (s: AgentSpec) => void;
}) {
  const tt = useShipT();
  const res = catalog?.resources;
  // Tools in the spec that no group lists any more (a removed deployment): still shown so they can be removed.
  const listed = new Set<string>([
    ...(catalog?.tools ?? []).map((t) => t.name),
    ...FAMILY_GROUPS.flatMap((g) => (res?.[g.key] ?? []).map((r) => r.tool ?? '')),
  ]);
  const orphans = spec.tools.filter((t) => !listed.has(t));
  const group = (title: string, help: HelpId, rows: { name: string; label: string; description?: string }[]) => (
    <section key={title} className="space-y-1">
      <h4 className="flex items-center gap-1 text-[12.5px] font-semibold">
        {title} <HelpTip id={help} />
      </h4>
      {rows.length === 0 ? (
        <p className="hint text-[12px]">{tt('builder.tools.noneHere')}</p>
      ) : (
        <ul className="divide-y divide-ink-100 dark:divide-ink-800">
          {rows.map((r) => (
            <ToolRow key={r.name} {...r} spec={spec} catalog={catalog} disabled={disabled} onChange={onChange} />
          ))}
        </ul>
      )}
    </section>
  );
  const resRows = (items: CatalogResource[] | undefined) =>
    (items ?? [])
      .filter((r) => r.tool && !(selfName && r.tool === `agent:${selfName}`))
      .map((r) => ({ name: r.tool as string, label: r.name, description: r.tool }));
  return (
    <div className="space-y-4">
      {group(
        tt('builder.tools.builtin'),
        'workspace.agentShipToolsBuiltin',
        (catalog?.tools ?? []).map((t) => ({ name: t.name, label: t.name, description: t.description })),
      )}
      {FAMILY_GROUPS.map((g) => group(tt(`builder.tools.${g.key}`), g.help, resRows(res?.[g.key])))}
      {orphans.length > 0
        ? group(
            tt('builder.tools.other'),
            'workspace.agentTools',
            orphans.map((n) => ({ name: n, label: n })),
          )
        : null}
    </div>
  );
}

// ------------------------------------------------------------------ the form

export function SpecForm({
  wsId,
  spec,
  onChange,
  catalog,
  selfName,
  disabled,
  onValidity,
}: {
  wsId: string;
  spec: AgentSpec;
  onChange: (s: AgentSpec) => void;
  catalog: AgentCatalog | undefined;
  selfName?: string;
  disabled: boolean;
  onValidity: (id: string, ok: boolean) => void;
}) {
  const tt = useShipT();
  const [picker, setPicker] = useState(false);
  const [denyText, setDenyText] = useState((spec.deny ?? []).join('\n'));
  const defaults = catalog?.defaults.limits;
  const limits = { ...(defaults ?? {}), ...(spec.limits ?? {}) } as Partial<AgentLimits>;
  const endpoints = catalog?.resources?.llm_endpoints ?? [];
  const model = spec.model ?? { backend: 'workspace' as const };
  const memory = spec.memory;
  const rag = spec.rag;
  const set = (patch: Partial<AgentSpec>) => onChange({ ...spec, ...patch });
  const numberOr = (v: string): number | undefined => (v.trim() === '' ? undefined : Number(v));

  return (
    <div className="space-y-6">
      {/* instructions */}
      <section className="space-y-2">
        <Field label={tt('builder.instructions')} htmlFor="spec-instructions" help="workspace.agentInstructions">
          <textarea
            id="spec-instructions"
            className={`${inputCls} min-h-[8rem]`}
            maxLength={8000}
            disabled={disabled}
            value={spec.instructions}
            onChange={(e) => set({ instructions: e.target.value })}
          />
        </Field>
        {!disabled ? (
          <div className="flex items-center gap-1">
            <button type="button" className="btn-secondary inline-flex items-center gap-1" onClick={() => setPicker(true)}>
              <BookOpen className="h-3.5 w-3.5" aria-hidden />
              {tt('builder.prompt.open')}
            </button>
            <HelpTip id="workspace.agentShipPromptPicker" />
          </div>
        ) : null}
        <PromptPicker wsId={wsId} open={picker} onClose={() => setPicker(false)} onPick={(text) => set({ instructions: text })} />
      </section>

      {/* model */}
      <section className="grid gap-3 md:grid-cols-2">
        <Field label={tt('builder.model')} htmlFor="spec-model" help="workspace.agentShipModel">
          <select
            id="spec-model"
            className={inputCls}
            disabled={disabled}
            value={model.backend === 'endpoint' ? `endpoint:${model.alias}` : 'workspace'}
            onChange={(e) => {
              const v = e.target.value;
              set({ model: v === 'workspace' ? { backend: 'workspace' } : { backend: 'endpoint', alias: v.slice('endpoint:'.length) } });
            }}
          >
            <option value="workspace">{tt('builder.modelWorkspace')}</option>
            {endpoints.map((ep) => (
              <option key={ep.name} value={`endpoint:${ep.name}`}>
                {tt('builder.modelEndpoint', { name: ep.name })}
              </option>
            ))}
            {model.backend === 'endpoint' && !endpoints.some((e) => e.name === model.alias) ? (
              <option value={`endpoint:${model.alias}`}>{tt('builder.modelEndpoint', { name: model.alias })}</option>
            ) : null}
          </select>
        </Field>
        <Field label={tt('builder.runAs')} htmlFor="spec-run-as" help="workspace.agentShipRunAs">
          <select
            id="spec-run-as"
            className={inputCls}
            disabled={disabled}
            value={spec.run_as ?? 'initiator'}
            onChange={(e) => set({ run_as: e.target.value === 'agent' ? 'agent' : undefined })}
          >
            <option value="initiator">{tt('builder.runAsInitiator')}</option>
            <option value="agent">{tt('builder.runAsAgent')}</option>
          </select>
        </Field>
      </section>

      {/* tools */}
      <section className="space-y-2">
        <h3 className="flex items-center gap-1 text-sm font-semibold">
          {tt('builder.tools.title')} <HelpTip id="workspace.agentTools" />
        </h3>
        <ToolsPicker spec={spec} catalog={catalog} selfName={selfName} disabled={disabled} onChange={onChange} />
      </section>

      {/* approvals */}
      <section className="grid gap-3 md:grid-cols-3">
        <Field label={tt('builder.writeMode')} htmlFor="spec-write" help="workspace.agentWriteMode">
          <select
            id="spec-write"
            className={inputCls}
            disabled={disabled}
            value={spec.approval?.write ?? 'approve'}
            onChange={(e) => set({ approval: { ...(spec.approval ?? {}), write: e.target.value as WriteMode } })}
          >
            {(['approve', 'auto', 'deny'] as const).map((m) => (
              <option key={m} value={m}>
                {tt(`builder.override.${m}`)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={tt('builder.destructiveMode')} htmlFor="spec-destructive" help="workspace.agentShipDestructiveMode">
          <select
            id="spec-destructive"
            className={inputCls}
            disabled={disabled}
            value={spec.approval?.destructive ?? 'approve'}
            onChange={(e) =>
              set({ approval: { ...(spec.approval ?? {}), destructive: e.target.value as 'approve' | 'deny' } })
            }
          >
            <option value="approve">{tt('builder.override.approve')}</option>
            <option value="deny">{tt('builder.override.deny')}</option>
          </select>
        </Field>
        <Field label={tt('builder.deny')} htmlFor="spec-deny" help="workspace.agentShipDeny" hint={tt('builder.denyHint')}>
          <textarea
            id="spec-deny"
            className={`${monoCls} min-h-[3rem]`}
            disabled={disabled}
            value={denyText}
            onChange={(e) => {
              setDenyText(e.target.value);
              set({ deny: parseDeny(e.target.value) });
            }}
          />
        </Field>
      </section>

      {/* limits */}
      <section className="space-y-2">
        <h3 className="flex items-center gap-1 text-sm font-semibold">
          {tt('builder.limits')} <HelpTip id="workspace.agentLimits" />
        </h3>
        <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
          {LIMIT_KEYS.map(({ key, help, min, max }) => (
            <Field key={key} label={tt(`builder.limit.${key}`)} htmlFor={`spec-${key}`} help={help}>
              <input
                id={`spec-${key}`}
                type="number"
                min={min}
                max={max}
                className={inputCls}
                disabled={disabled}
                value={limits[key] ?? ''}
                onChange={(e) => {
                  const v = numberOr(e.target.value);
                  const next: Partial<AgentLimits> = { ...(spec.limits ?? {}) };
                  if (v === undefined || Number.isNaN(v)) delete next[key];
                  else next[key] = Math.trunc(v);
                  set({ limits: next });
                }}
              />
            </Field>
          ))}
        </div>
        <div className="max-w-xs">
          <Field
            label={tt('builder.budgetRun')}
            htmlFor="spec-budget"
            help="workspace.agentShipBudgetRun"
            hint={tt('builder.budgetRunHint')}
          >
            <input
              id="spec-budget"
              type="number"
              min={0}
              max={1000}
              step={0.01}
              className={inputCls}
              disabled={disabled}
              value={spec.budget?.max_cost_usd ?? ''}
              onChange={(e) => {
                const v = numberOr(e.target.value);
                set({ budget: v && v > 0 ? { max_cost_usd: v } : undefined });
              }}
            />
          </Field>
        </div>
      </section>

      {/* memory */}
      <section className="space-y-2">
        <div className="flex items-center gap-2">
          <input
            id="spec-memory-on"
            type="checkbox"
            disabled={disabled}
            checked={!!memory}
            onChange={(e) => set({ memory: e.target.checked ? { thread_messages: 10, long_term: false } : undefined })}
          />
          <label htmlFor="spec-memory-on" className="text-sm font-semibold">
            {tt('builder.memory.title')}
          </label>
          <HelpTip id="workspace.agentShipMemory" />
        </div>
        {memory ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Field label={tt('builder.memory.threadMessages')} htmlFor="spec-thread-msgs" help="workspace.agentShipThreadMessages">
              <input
                id="spec-thread-msgs"
                type="number"
                min={0}
                max={50}
                className={inputCls}
                disabled={disabled}
                value={memory.thread_messages ?? 10}
                onChange={(e) => set({ memory: { ...memory, thread_messages: Math.trunc(Number(e.target.value) || 0) } })}
              />
            </Field>
            <div className="space-y-1">
              <div className="flex items-center gap-1.5 pt-5">
                <input
                  id="spec-long-term"
                  type="checkbox"
                  disabled={disabled}
                  checked={!!memory.long_term}
                  onChange={(e) =>
                    set({
                      memory: e.target.checked
                        ? { ...memory, long_term: true, recall_k: memory.recall_k ?? 3, retention_days: memory.retention_days ?? 90 }
                        : { thread_messages: memory.thread_messages, long_term: false },
                    })
                  }
                />
                <label htmlFor="spec-long-term" className="text-[12.5px] font-medium">
                  {tt('builder.memory.longTerm')}
                </label>
                <HelpTip id="workspace.agentShipLongTerm" />
              </div>
            </div>
            {memory.long_term ? (
              <>
                <Field label={tt('builder.memory.recallK')} htmlFor="spec-recall" help="workspace.agentShipRecallK">
                  <input
                    id="spec-recall"
                    type="number"
                    min={0}
                    max={10}
                    className={inputCls}
                    disabled={disabled}
                    value={memory.recall_k ?? 3}
                    onChange={(e) => set({ memory: { ...memory, recall_k: Math.trunc(Number(e.target.value) || 0) } })}
                  />
                </Field>
                <Field label={tt('builder.memory.retention')} htmlFor="spec-retention" help="workspace.agentShipRetention">
                  <input
                    id="spec-retention"
                    type="number"
                    min={1}
                    max={3650}
                    className={inputCls}
                    disabled={disabled}
                    value={memory.retention_days ?? 90}
                    onChange={(e) =>
                      set({ memory: { ...memory, retention_days: Math.max(1, Math.trunc(Number(e.target.value) || 1)) } })
                    }
                  />
                </Field>
              </>
            ) : null}
          </div>
        ) : null}
      </section>

      {/* RAG */}
      <section className="space-y-2">
        <h3 className="flex items-center gap-1 text-sm font-semibold">
          {tt('builder.rag.title')} <HelpTip id="workspace.agentShipRag" />
        </h3>
        {(catalog?.resources?.rag_pipelines ?? []).length === 0 ? (
          <p className="hint text-[12px]">{tt('builder.rag.none')}</p>
        ) : (
          <div className="flex flex-wrap items-end gap-4">
            <ul className="space-y-1">
              {(catalog?.resources?.rag_pipelines ?? []).map((p) => {
                const pid = p.id ?? '';
                const on = rag?.pipelines.includes(pid) ?? false;
                return (
                  <li key={pid} className="flex items-center gap-2 text-[13px]">
                    <input
                      id={`spec-rag-${pid}`}
                      type="checkbox"
                      disabled={disabled}
                      checked={on}
                      onChange={() => {
                        const cur = rag?.pipelines ?? [];
                        const next = on ? cur.filter((x) => x !== pid) : [...cur, pid].slice(0, 5);
                        set({ rag: next.length ? { pipelines: next, top_k: rag?.top_k ?? 4 } : undefined });
                      }}
                    />
                    <label htmlFor={`spec-rag-${pid}`}>{p.name}</label>
                  </li>
                );
              })}
            </ul>
            {rag ? (
              <div className="w-28">
                <Field label={tt('builder.rag.topK')} htmlFor="spec-topk" help="workspace.agentShipRagTopK">
                  <input
                    id="spec-topk"
                    type="number"
                    min={1}
                    max={10}
                    className={inputCls}
                    disabled={disabled}
                    value={rag.top_k ?? 4}
                    onChange={(e) => set({ rag: { ...rag, top_k: Math.max(1, Math.trunc(Number(e.target.value) || 1)) } })}
                  />
                </Field>
              </div>
            ) : null}
          </div>
        )}
      </section>

      {/* guardrails */}
      <section className="space-y-2">
        <h3 className="flex items-center gap-1 text-sm font-semibold">
          {tt('builder.guard.title')} <HelpTip id="workspace.agentShipGuardrails" />
        </h3>
        <GuardrailsEditor
          value={spec.guardrails}
          disabled={disabled}
          onValidity={onValidity}
          onChange={(guardrails) => set({ guardrails })}
        />
      </section>

      {/* output schema */}
      <section>
        <JsonObjectField
          id="spec-output-schema"
          label={tt('builder.outputSchema')}
          help="workspace.agentShipOutputSchema"
          value={spec.output_schema ?? null}
          disabled={disabled}
          onValidity={onValidity}
          onChange={(output_schema) => set({ output_schema })}
        />
      </section>
    </div>
  );
}

// ------------------------------------------------------------------ the tab

export function BuilderTab({
  wsId,
  agent,
  catalog,
  canWrite,
}: {
  wsId: string;
  agent: Agent;
  catalog: AgentCatalog | undefined;
  canWrite: boolean;
}) {
  const tt = useShipT();
  const qc = useQueryClient();
  const initial = useMemo<AgentSpec>(() => agent.spec ?? { instructions: '', tools: [] }, [agent.spec]);
  const [spec, setSpec] = useState<AgentSpec>(initial);
  const [mode, setMode] = useState<'form' | 'json'>('form');
  const [jsonText, setJsonText] = useState('');
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [invalid, setInvalid] = useState<Record<string, boolean>>({});
  const [note, setNote] = useState('');
  const [description, setDescription] = useState(agent.description ?? '');
  const [formKey, setFormKey] = useState(0);
  const [saved, setSaved] = useState<number | null>(null);
  const disabled = !canWrite || agent.status !== 'active';

  const onValidity = (id: string, ok: boolean) => setInvalid((cur) => ({ ...cur, [id]: !ok }));
  const anyInvalid = Object.values(invalid).some(Boolean);

  const toJson = () => {
    setJsonText(prettySpec(spec));
    setJsonError(null);
    setMode('json');
  };
  /** Parse the JSON editor into the spec; false (and an error) when it is not a spec. */
  const applyJson = (): AgentSpec | null => {
    try {
      const parsed = JSON.parse(jsonText) as unknown;
      if (!isSpecLike(parsed)) {
        setJsonError(tt('builder.jsonNotSpec'));
        return null;
      }
      const next = fromJson(parsed);
      setSpec(next);
      setJsonError(null);
      return next;
    } catch (e) {
      setJsonError(tt('builder.jsonInvalid', { reason: e instanceof Error ? e.message : String(e) }));
      return null;
    }
  };
  const toForm = () => {
    if (applyJson()) {
      setInvalid({});
      setFormKey((k) => k + 1); // remount the form so its text fields show the new values
      setMode('form');
    }
  };

  const save = useMutation({
    mutationFn: async () => {
      const body = mode === 'json' ? applyJson() : spec;
      if (!body) throw new Error(tt('builder.jsonNotSpec'));
      if ((agent.description ?? '') !== description) {
        await agentApi.patch(wsId, agent.id, { description });
      }
      return agentApi.createVersion(wsId, agent.id, { spec: body, note: note.trim() || undefined });
    },
    onSuccess: (v) => {
      setSaved(v.version);
      setNote('');
      qc.invalidateQueries({ queryKey: ['agent', wsId, agent.id] });
      qc.invalidateQueries({ queryKey: ['agent-versions', wsId, agent.id] });
      qc.invalidateQueries({ queryKey: ['agents', wsId] });
    },
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <div role="group" aria-label={tt('builder.mode')} className="inline-flex rounded-md border border-ink-200 dark:border-ink-700">
          <button
            type="button"
            aria-pressed={mode === 'form'}
            className={`px-3 py-1 text-[13px] ${mode === 'form' ? 'bg-ink-100 font-medium dark:bg-ink-800' : ''}`}
            onClick={() => (mode === 'json' ? toForm() : undefined)}
          >
            {tt('builder.modeForm')}
          </button>
          <button
            type="button"
            aria-pressed={mode === 'json'}
            className={`px-3 py-1 text-[13px] ${mode === 'json' ? 'bg-ink-100 font-medium dark:bg-ink-800' : ''}`}
            onClick={() => (mode === 'form' ? toJson() : undefined)}
          >
            {tt('builder.modeJson')}
          </button>
        </div>
        <HelpTip id="workspace.agentShipBuilderMode" />
        <span className="hint text-[12px]">{tt('builder.editingFrom', { version: agent.latest_version })}</span>
      </div>

      <div className="max-w-2xl">
        <Field label={tt('builder.description')} htmlFor="spec-description" help="workspace.agentShipDescription">
          <input
            id="spec-description"
            className={inputCls}
            maxLength={2000}
            disabled={disabled}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
      </div>

      {mode === 'form' ? (
        <SpecForm
          key={formKey}
          wsId={wsId}
          spec={spec}
          onChange={setSpec}
          catalog={catalog}
          selfName={agent.name}
          disabled={disabled}
          onValidity={onValidity}
        />
      ) : (
        <Field label={tt('builder.jsonLabel')} htmlFor="spec-json" help="workspace.agentShipBuilderMode">
          <textarea
            id="spec-json"
            className={`${monoCls} min-h-[24rem]`}
            spellCheck={false}
            disabled={disabled}
            value={jsonText}
            onChange={(e) => setJsonText(e.target.value)}
          />
          {jsonError ? (
            <p role="alert" className="text-[12px] text-red-600 dark:text-red-400">
              {jsonError}
            </p>
          ) : null}
        </Field>
      )}

      {canWrite ? (
        <div className="space-y-2 rounded-md border border-ink-200 p-3 dark:border-ink-700">
          <div className="max-w-xl">
            <Field label={tt('builder.note')} htmlFor="spec-note" help="workspace.agentShipVersionNote">
              <input
                id="spec-note"
                className={inputCls}
                maxLength={500}
                disabled={disabled}
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
            </Field>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              className="btn-primary"
              disabled={disabled || save.isPending || anyInvalid || !spec.instructions.trim()}
              onClick={() => save.mutate()}
            >
              {save.isPending ? tt('builder.saving') : tt('builder.save')}
            </button>
            <span className="hint text-[12px]">{tt('builder.saveHint')}</span>
            {saved != null && !save.isPending && !save.isError ? (
              <span role="status" className="pill-success">
                {tt('builder.saved', { version: saved })}
              </span>
            ) : null}
          </div>
          <ErrorLine error={save.error} />
        </div>
      ) : (
        <p className="hint">{tt('common.readOnly')}</p>
      )}
    </div>
  );
}
