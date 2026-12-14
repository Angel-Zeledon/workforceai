/** Guided first run per persona: steps from real data, the person's own choices, sample packs. */
import { api } from '@/api/client';
import type { Persona } from '@/nav/personas';

export interface OnboardingStep {
  key: string;
  /** How many of what the step asks for the workspace holds. */
  count: number;
  done: boolean;
  /** The person marked it "not for me" (and it is not done). */
  skipped: boolean;
}

export type PackItemStatus = 'created' | 'existing' | 'failed';

export interface PackItem {
  key: string;
  kind: 'data_source' | 'suite' | 'project' | 'pipeline' | 'pivot' | 'prompt' | string;
  name: string;
  status: PackItemStatus;
  id: string | null;
  /** Error code of a failed item (translated through the `errors` namespace). */
  code?: string;
  extra?: Record<string, string>;
}

export type TourStatus = 'done' | 'dismissed';

export interface PersonaProgress {
  persona: Persona;
  steps: OnboardingStep[];
  done: number;
  total: number;
  /** Every step is done or skipped. */
  complete: boolean;
  next_step: string | null;
  dismissed: boolean;
  tours: Record<string, TourStatus>;
  sample_pack: { at: string; items: PackItem[] } | null;
  refs: {
    first_project_id: string | null;
    first_pipeline_spec_id: string | null;
    succeeded_run_id: string | null;
  };
}

export interface StatePatch {
  dismissed?: boolean;
  skip?: string[];
  unskip?: string[];
  tours?: Record<string, TourStatus>;
}

export const personaOnboardingApi = {
  get: (workspaceId: string, persona: Persona) =>
    api.get<PersonaProgress>(`/workspaces/${workspaceId}/onboarding/${persona}`).then((r) => r.data),
  patch: (workspaceId: string, persona: Persona, body: StatePatch) =>
    api.patch<PersonaProgress>(`/workspaces/${workspaceId}/onboarding/${persona}`, body).then((r) => r.data),
  samplePack: (workspaceId: string, persona: Persona, language: 'en' | 'es') =>
    api
      .post<{ persona: Persona; items: PackItem[]; progress: PersonaProgress }>(
        `/workspaces/${workspaceId}/onboarding/${persona}/sample-pack`,
        { language },
      )
      .then((r) => r.data),
};
