import { useState, type KeyboardEvent } from 'react';
import { usePt } from './usePt';
import type { PipelineStep, StepStatus, ValidationIssue } from '@/api/orchestrationTypes';
import { NODE_H, NODE_W, layoutLayers, statusTone, type NodeTone } from './graph';

const TONE_HEX: Record<NodeTone, string> = {
  success: '#16a34a',
  danger: '#dc2626',
  accent: '#2563eb',
  warn: '#d97706',
  neutral: '#94a3b8',
};

export interface DagCanvasProps {
  steps: readonly PipelineStep[];
  selectedId?: string | null;
  /** Run view: status of each base step (colours the nodes). */
  statusById?: Record<string, StepStatus | undefined>;
  issues?: readonly ValidationIssue[];
  readOnly?: boolean;
  onSelect?: (id: string | null) => void;
  onConnect?: (from: string, to: string) => void;
  onDisconnect?: (from: string, to: string) => void;
}

function edgePath(x1: number, y1: number, x2: number, y2: number): string {
  const dx = Math.max((x2 - x1) / 2, 24);
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
}

/**
 * SVG view of a pipeline: nodes by layer, edges as curves. Editing is by
 * clicking (no dragging): click the right dot of a step, then the left dot of
 * the one that must wait for it; click a link to remove it.
 */
export function DagCanvas({
  steps,
  selectedId = null,
  statusById,
  issues = [],
  readOnly = false,
  onSelect,
  onConnect,
  onDisconnect,
}: DagCanvasProps) {
  const { t } = usePt();
  const [linkFrom, setLinkFrom] = useState<string | null>(null);
  const layout = layoutLayers(steps);
  const pos = new Map(layout.nodes.map((n) => [n.id, n]));
  const issueIds = new Set(issues.map((i) => i.step_id).filter(Boolean) as string[]);
  const byId = new Map(steps.map((s) => [s.id, s]));

  const press = (fn: () => void) => (e: KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      fn();
    }
  };

  return (
    <div className="overflow-auto rounded-lg border border-ink-200 dark:border-ink-700" data-testid="dag-canvas">
      <svg
        width={Math.max(layout.width, 360)}
        height={Math.max(layout.height, 80)}
        viewBox={`0 0 ${Math.max(layout.width, 360)} ${Math.max(layout.height, 80)}`}
        role="group"
        aria-label={t('pipelines.editor.canvas')}
        onClick={() => {
          setLinkFrom(null);
          onSelect?.(null);
        }}
      >
        {layout.edges.map((e) => {
          const a = pos.get(e.from);
          const b = pos.get(e.to);
          if (!a || !b) return null;
          const d = edgePath(a.x + NODE_W, a.y + NODE_H / 2, b.x, b.y + NODE_H / 2);
          return (
            <g key={`${e.from}->${e.to}`}>
              <path d={d} fill="none" stroke="#94a3b8" strokeWidth={1.5} />
              {!readOnly && (
                <path
                  d={d}
                  fill="none"
                  stroke="transparent"
                  strokeWidth={12}
                  role="button"
                  tabIndex={0}
                  aria-label={t('pipelines.editor.removeLink', { from: e.from, to: e.to })}
                  className="cursor-pointer"
                  onClick={(ev) => {
                    ev.stopPropagation();
                    onDisconnect?.(e.from, e.to);
                  }}
                  onKeyDown={press(() => onDisconnect?.(e.from, e.to))}
                />
              )}
            </g>
          );
        })}
        {layout.nodes.map((n) => {
          const step = byId.get(n.id);
          if (!step) return null;
          const tone = statusTone(statusById?.[n.id]);
          const color = issueIds.has(n.id) ? TONE_HEX.danger : TONE_HEX[tone];
          const selected = selectedId === n.id;
          const status = statusById?.[n.id];
          return (
            <g key={n.id} transform={`translate(${n.x} ${n.y})`}>
              <g
                role="button"
                tabIndex={0}
                aria-pressed={selected}
                aria-label={t('pipelines.editor.node', { id: n.id, type: step.type })}
                data-status={status ?? 'none'}
                className="cursor-pointer"
                onClick={(ev) => {
                  ev.stopPropagation();
                  onSelect?.(n.id);
                }}
                onKeyDown={press(() => onSelect?.(n.id))}
              >
                <rect
                  width={NODE_W}
                  height={NODE_H}
                  rx={8}
                  fill={color}
                  fillOpacity={0.12}
                  stroke={color}
                  strokeWidth={selected ? 3 : 1.5}
                />
                <text x={12} y={23} className="fill-current text-ink-900 dark:text-ink-50" fontSize={13} fontWeight={600}>
                  {(step.name || step.id).slice(0, 22)}
                </text>
                <text x={12} y={42} className="fill-current text-ink-500 dark:text-ink-400" fontSize={11}>
                  {step.type}
                  {status ? ` · ${t(`pipelines.stepStatus.${status}`)}` : ''}
                  {step.foreach ? ' ×N' : ''}
                </text>
              </g>
              {!readOnly && (
                <>
                  <circle
                    cx={0}
                    cy={NODE_H / 2}
                    r={6}
                    fill={linkFrom && linkFrom !== n.id ? '#2563eb' : '#fff'}
                    stroke="#64748b"
                    role="button"
                    tabIndex={0}
                    aria-label={t('pipelines.editor.connectTo', { id: n.id })}
                    className="cursor-pointer"
                    onClick={(ev) => {
                      ev.stopPropagation();
                      if (linkFrom && linkFrom !== n.id) onConnect?.(linkFrom, n.id);
                      setLinkFrom(null);
                    }}
                    onKeyDown={press(() => {
                      if (linkFrom && linkFrom !== n.id) onConnect?.(linkFrom, n.id);
                      setLinkFrom(null);
                    })}
                  />
                  <circle
                    cx={NODE_W}
                    cy={NODE_H / 2}
                    r={6}
                    fill={linkFrom === n.id ? '#2563eb' : '#fff'}
                    stroke="#64748b"
                    role="button"
                    tabIndex={0}
                    aria-pressed={linkFrom === n.id}
                    aria-label={t('pipelines.editor.connectFrom', { id: n.id })}
                    className="cursor-pointer"
                    onClick={(ev) => {
                      ev.stopPropagation();
                      setLinkFrom(linkFrom === n.id ? null : n.id);
                    }}
                    onKeyDown={press(() => setLinkFrom(linkFrom === n.id ? null : n.id))}
                  />
                </>
              )}
            </g>
          );
        })}
        {steps.length === 0 && (
          <text x={24} y={40} className="fill-current text-ink-500" fontSize={13}>
            {t('pipelines.editor.emptyCanvas')}
          </text>
        )}
      </svg>
      {linkFrom && !readOnly && (
        <p className="m-0 border-t border-ink-200 px-3 py-1.5 text-xs text-ink-500 dark:border-ink-700 dark:text-ink-400" role="status">
          {t('pipelines.editor.linking', { id: linkFrom })}
        </p>
      )}
    </div>
  );
}
