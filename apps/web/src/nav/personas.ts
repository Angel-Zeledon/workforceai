/**
 * Persona presets (nav-personas, U§5): what each kind of person sees first.
 *
 * A preset only reorders and opens/closes sidebar groups, picks the role home
 * and the mobile tabs. It never hides anything and never grants anything:
 * permissions stay with workspace roles (decision 2026-12-13 #5).
 *
 * Pure, so the shell, the home page and the tests share one definition.
 */
import type { LucideIcon } from 'lucide-react';
import { Bot, ChartPie, Database, FlaskConical, Rocket } from 'lucide-react';
import { NAV_GROUPS, type NavGroupId } from '@/nav/routes';

export const PERSONAS = ['de', 'ds', 'da', 'mle', 'ae'] as const;
export type Persona = (typeof PERSONAS)[number];

export interface PersonaPreset {
  id: Persona;
  icon: LucideIcon;
  /** Groups this persona works in, most used first (open by default, listed first). */
  focus: readonly NavGroupId[];
  /** The three groups of the mobile tab bar (after Home). */
  mobile: readonly [NavGroupId, NavGroupId, NavGroupId];
}

export const PERSONA_PRESETS: Record<Persona, PersonaPreset> = {
  de: { id: 'de', icon: Database, focus: ['data', 'automate'], mobile: ['data', 'automate', 'analyze'] },
  ds: { id: 'ds', icon: FlaskConical, focus: ['build', 'data'], mobile: ['build', 'data', 'ship'] },
  da: { id: 'da', icon: ChartPie, focus: ['analyze', 'data'], mobile: ['analyze', 'data', 'build'] },
  mle: { id: 'mle', icon: Rocket, focus: ['ship', 'automate'], mobile: ['ship', 'automate', 'build'] },
  ae: { id: 'ae', icon: Bot, focus: ['ai', 'ship'], mobile: ['ai', 'ship', 'data'] },
};

/** Default order when no persona is set (also the tie-break order). */
export const DEFAULT_GROUP_ORDER: readonly NavGroupId[] = NAV_GROUPS.map((g) => g.id);
/** Mobile groups when no persona is set. */
export const DEFAULT_MOBILE_GROUPS: readonly NavGroupId[] = ['data', 'build', 'ship'];

export function isPersona(v: unknown): v is Persona {
  return typeof v === 'string' && (PERSONAS as readonly string[]).includes(v);
}

/** Valid, unique personas in the person's order. */
export function cleanPersonas(raw: unknown): Persona[] {
  if (!Array.isArray(raw)) return [];
  return [...new Set(raw.filter(isPersona))];
}

export interface NavLayout {
  /** Group order: Home, then the focus groups of every chosen persona (in order), then the rest. */
  order: NavGroupId[];
  /** Groups open by default (everything when no persona is set). */
  open: Set<NavGroupId>;
  /** Groups of the mobile tab bar after Home. */
  mobile: NavGroupId[];
}

/**
 * Sidebar layout for a set of personas (multi-select: the first one is the
 * primary and decides the mobile tabs; the others add their focus groups).
 */
export function navLayoutFor(personas: readonly Persona[]): NavLayout {
  if (personas.length === 0) {
    return { order: [...DEFAULT_GROUP_ORDER], open: new Set(DEFAULT_GROUP_ORDER), mobile: [...DEFAULT_MOBILE_GROUPS] };
  }
  const focus: NavGroupId[] = ['home'];
  for (const p of personas) for (const g of PERSONA_PRESETS[p].focus) if (!focus.includes(g)) focus.push(g);
  const order = [...focus, ...DEFAULT_GROUP_ORDER.filter((g) => !focus.includes(g))];
  return { order, open: new Set(focus), mobile: [...PERSONA_PRESETS[personas[0]!].mobile] };
}

/**
 * Whether a group shows its items: the person's own choice wins, then the
 * group holding the current page, then the preset.
 */
export function isGroupOpen(
  group: NavGroupId,
  layout: NavLayout,
  manual: Partial<Record<NavGroupId, boolean>>,
  activeGroup: NavGroupId | undefined,
): boolean {
  if (group === activeGroup) return true;
  const own = manual[group];
  if (own !== undefined) return own;
  return layout.open.has(group);
}
