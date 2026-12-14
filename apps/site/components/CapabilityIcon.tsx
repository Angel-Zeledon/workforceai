import {
  Activity,
  Boxes,
  BrainCircuit,
  Database,
  GitBranch,
  Layers,
  LineChart,
  MessagesSquare,
  Rocket,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  TerminalSquare,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

import type { CapabilityIcon as IconName } from '@/lib/capabilities';

const ICONS: Record<IconName, LucideIcon> = {
  tracking: LineChart,
  notebooks: TerminalSquare,
  automl: Sparkles,
  deep: BrainCircuit,
  hpo: SlidersHorizontal,
  data: Database,
  registry: ShieldCheck,
  serving: Rocket,
  monitoring: Activity,
  pipelines: GitBranch,
  genai: MessagesSquare,
  scale: Boxes,
  security: Layers,
};

export function CapabilityIcon({ name, className }: { name: IconName; className?: string }) {
  const Icon = ICONS[name];
  return <Icon className={className} aria-hidden />;
}
