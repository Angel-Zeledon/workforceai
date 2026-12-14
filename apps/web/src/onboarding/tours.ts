/**
 * Page tours: which pages offer one and what they point at. The wording lives in
 * `onboarding.json` (`tours.<id>`); the ids are the ones the server accepts.
 */
export const TOUR_IDS = ['datasets', 'studio', 'orchestration', 'dashboards', 'deployments', 'models', 'features', 'prompts', 'agents', 'rag'] as const;

export type TourId = (typeof TOUR_IDS)[number];

/** Steps of each tour (ids of `tours.<page>.steps.<id>` in `onboarding.json`). */
export const TOURS: Record<TourId, { steps: readonly { id: string }[] }> = {
  datasets: { steps: [{ id: 'what' }, { id: 'add' }, { id: 'versions' }, { id: 'next' }] },
  studio: { steps: [{ id: 'what' }, { id: 'steps' }, { id: 'train' }, { id: 'next' }] },
  orchestration: { steps: [{ id: 'what' }, { id: 'steps' }, { id: 'triggers' }, { id: 'next' }] },
  dashboards: { steps: [{ id: 'what' }, { id: 'panels' }, { id: 'share' }, { id: 'next' }] },
  deployments: { steps: [{ id: 'what' }, { id: 'versions' }, { id: 'monitor' }, { id: 'next' }] },
  models: { steps: [{ id: 'what' }, { id: 'versions' }, { id: 'approval' }, { id: 'next' }] },
  features: { steps: [{ id: 'what' }, { id: 'views' }, { id: 'training' }, { id: 'next' }] },
  prompts: { steps: [{ id: 'what' }, { id: 'versions' }, { id: 'aliases' }, { id: 'next' }] },
  agents: { steps: [{ id: 'what' }, { id: 'tools' }, { id: 'approvals' }, { id: 'next' }] },
  rag: { steps: [{ id: 'what' }, { id: 'sources' }, { id: 'ask' }, { id: 'next' }] },
};
