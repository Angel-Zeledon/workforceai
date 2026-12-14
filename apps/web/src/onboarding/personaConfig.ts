/**
 * What each persona's guided start looks like: the steps (keys shared with the server's
 * detectors in `onboarding/steps.py`, checked by a test), where each step leads, the "(?)"
 * tip of each and the lesson of the learning site that teaches it. Wording is in
 * `onboarding.json` (`personas.<id>.steps.<key>`).
 */
import type { LucideIcon } from 'lucide-react';
import {
  Bot,
  CalendarClock,
  CheckCircle2,
  Database,
  FileText,
  GitBranch,
  Layers,
  LineChart,
  MessageSquare,
  Package,
  Play,
  Presentation,
  Rocket,
  Search,
  Server,
  Share2,
  ShieldCheck,
  Shapes,
  Table2,
  Activity,
  Workflow,
} from 'lucide-react';
import type { HelpId } from '@/components/ui/HelpTip';
import type { LearnLink } from '@/onboarding/learn';
import type { Persona } from '@/nav/personas';
import type { PersonaProgress } from '@/api/onboardingPersonas';

/** What a step link may need to know. */
export interface LinkCtx {
  /** `/workspaces/<id>` */
  w: string;
  refs: PersonaProgress['refs'];
}

export interface StepConfig {
  key: string;
  icon: LucideIcon;
  to: (c: LinkCtx) => string;
  help: HelpId;
  learn: LearnLink;
}

export interface PersonaConfig {
  steps: StepConfig[];
  /** The track of the learning site for this persona. */
  track: LearnLink;
  /** Where "what to do next" points when the workspace is empty (the persona's first page). */
  start: (c: LinkCtx) => string;
}

const studio = (c: LinkCtx) =>
  c.refs.first_project_id
    ? `${c.w}/projects/${c.refs.first_project_id}/pipeline-studio${
        c.refs.first_pipeline_spec_id ? `/${c.refs.first_pipeline_spec_id}` : ''
      }`
    : `${c.w}/projects`;

const L = (course: string, module: string, step: string): LearnLink => ({ course, module, step });

export const PERSONA_ONBOARDING: Record<Persona, PersonaConfig> = {
  de: {
    steps: [
      { key: 'source', icon: Database, to: (c) => `${c.w}/datasets`, help: 'onboarding.stepSource', learn: L('data-engineer', 'sources', 'connect-a-source') },
      { key: 'check', icon: ShieldCheck, to: (c) => `${c.w}/datasets`, help: 'onboarding.stepCheck', learn: L('data-engineer', 'quality', 'checks-and-quarantine') },
      { key: 'transform', icon: Shapes, to: (c) => `${c.w}/transforms`, help: 'onboarding.stepTransform', learn: L('data-engineer', 'handoff', 'hand-data-to-ds-and-da') },
      { key: 'workflow', icon: GitBranch, to: (c) => `${c.w}/orchestration`, help: 'onboarding.stepWorkflow', learn: L('data-engineer', 'pipelines', 'dag-pipelines') },
      { key: 'schedule', icon: CalendarClock, to: (c) => `${c.w}/schedules`, help: 'onboarding.stepSchedule', learn: L('data-engineer', 'freshness', 'keep-data-fresh') },
      { key: 'features', icon: Layers, to: (c) => `${c.w}/feature-store`, help: 'onboarding.stepFeatures', learn: L('data-engineer', 'features', 'feature-store') },
    ],
    learn: { course: 'data-engineer' },
    start: (c) => `${c.w}/datasets`,
  },
  ds: {
    steps: [
      { key: 'dataset', icon: Database, to: (c) => `${c.w}/datasets`, help: 'onboarding.stepDataset', learn: L('data-scientist', 'training-data', 'leak-free-training-data') },
      { key: 'pipeline', icon: GitBranch, to: studio, help: 'onboarding.stepPipeline', learn: L('foundations', 'pipelines', 'create-a-pipeline') },
      { key: 'train', icon: Play, to: studio, help: 'onboarding.stepTrain', learn: L('data-scientist', 'search', 'automl-and-autopilot') },
      {
        key: 'review',
        icon: LineChart,
        to: (c) => (c.refs.succeeded_run_id ? `/runs/${c.refs.succeeded_run_id}?tab=leaderboard` : studio(c)),
        help: 'onboarding.stepReview',
        learn: L('data-scientist', 'tracking', 'compare-and-report'),
      },
      { key: 'register', icon: Package, to: (c) => `${c.w}/models`, help: 'onboarding.stepRegister', learn: L('data-scientist', 'handoff', 'register-and-hand-off') },
    ],
    learn: { course: 'data-scientist' },
    start: (c) => `${c.w}/datasets`,
  },
  da: {
    steps: [
      { key: 'source', icon: Database, to: (c) => `${c.w}/datasets`, help: 'onboarding.stepSource', learn: L('data-analyst', 'know-your-data', 'read-a-data-profile') },
      { key: 'ask', icon: MessageSquare, to: (c) => `${c.w}/explore`, help: 'onboarding.stepAsk', learn: L('data-analyst', 'questions', 'ask-your-data') },
      { key: 'pivot', icon: Table2, to: (c) => `${c.w}/explore`, help: 'onboarding.stepPivot', learn: L('data-analyst', 'questions', 'start-with-a-question') },
      { key: 'dashboard', icon: Presentation, to: (c) => `${c.w}/dashboards`, help: 'onboarding.stepDashboard', learn: L('data-analyst', 'share', 'charts-and-shared-results') },
      { key: 'share', icon: Share2, to: (c) => `${c.w}/dashboards`, help: 'onboarding.stepShare', learn: L('data-analyst', 'share', 'client-portal') },
    ],
    learn: { course: 'data-analyst' },
    start: (c) => `${c.w}/datasets`,
  },
  mle: {
    steps: [
      { key: 'train', icon: Play, to: studio, help: 'onboarding.stepTrainMle', learn: L('foundations', 'training', 'start-a-run') },
      { key: 'register', icon: Package, to: (c) => `${c.w}/models`, help: 'onboarding.stepRegister', learn: L('dsmle', 'governance', 'registry-and-approvals') },
      { key: 'deploy', icon: Rocket, to: (c) => `${c.w}/deployments`, help: 'onboarding.stepDeploy', learn: L('dsmle', 'serving', 'serving-runtimes') },
      { key: 'monitor', icon: Activity, to: (c) => `${c.w}/monitoring`, help: 'onboarding.stepMonitor', learn: L('dsmle', 'monitoring-rai', 'model-monitoring') },
      { key: 'automate', icon: Workflow, to: (c) => `${c.w}/schedules`, help: 'onboarding.stepAutomate', learn: L('foundations', 'monitoring', 'alerts-and-retraining') },
    ],
    learn: { course: 'dsmle' },
    start: studio,
  },
  ae: {
    steps: [
      { key: 'endpoint', icon: Server, to: (c) => `${c.w}/llm-endpoints`, help: 'onboarding.stepEndpoint', learn: L('dsmle', 'pipelines-genai', 'prompts-traces-evaluation') },
      { key: 'prompt', icon: FileText, to: (c) => `${c.w}/prompts`, help: 'onboarding.stepPrompt', learn: L('dsmle', 'pipelines-genai', 'prompts-traces-evaluation') },
      { key: 'knowledge', icon: Search, to: (c) => `${c.w}/rag`, help: 'onboarding.stepKnowledge', learn: L('dsmle', 'pipelines-genai', 'prompts-traces-evaluation') },
      { key: 'agent', icon: Bot, to: (c) => `${c.w}/agents`, help: 'onboarding.stepAgent', learn: L('data-scientist', 'coming-soon', 'upload-run-diff-and-agents') },
      { key: 'evaluate', icon: CheckCircle2, to: (c) => `${c.w}/rag`, help: 'onboarding.stepEvaluate', learn: L('data-scientist', 'handoff', 'genai-evaluation-basics') },
      { key: 'trace', icon: Search, to: (c) => `${c.w}/traces`, help: 'onboarding.stepTrace', learn: L('dsmle', 'pipelines-genai', 'prompts-traces-evaluation') },
    ],
    learn: { course: 'dsmle', module: 'pipelines-genai' },
    start: (c) => `${c.w}/prompts`,
  },
};
