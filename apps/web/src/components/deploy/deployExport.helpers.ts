import type { KitTarget } from '@/api/endpoints';

/** Minimal trial shape the panel needs (a subset of `Trial` / `ResultTrial`). */
export interface PanelTrial {
  id: string;
  model_id: string;
  name: string | null;
  status: string;
  has_artifact: boolean;
  is_baseline?: boolean;
}

/** Succeeded, non-baseline trials with a stored pipeline: the deploy candidates. */
export function selectCandidates<T extends PanelTrial>(trials: T[]): T[] {
  return trials.filter((t) => t.status === 'succeeded' && t.has_artifact && !t.is_baseline);
}

/** Preferred trial when it is a candidate, else the first candidate. */
export function pickDefaultTrial<T extends PanelTrial>(
  trials: T[],
  preferredId?: string | null,
): T | null {
  const candidates = selectCandidates(trials);
  return candidates.find((t) => t.id === preferredId) ?? candidates[0] ?? null;
}

/** File-system-safe stem from a model id. */
export function safeStem(modelId: string): string {
  return modelId.replace(/[^A-Za-z0-9_.-]/g, '_') || 'model';
}

export interface KitInfo {
  target: KitTarget;
  label: string;
  description: string;
  steps: string[];
}

const README_NOTE = 'The README inside the zip has the exact commands for your account.';

export const KIT_TARGETS: KitInfo[] = [
  {
    target: 'docker',
    label: 'Docker',
    description: 'A container image with a FastAPI prediction service.',
    steps: [
      'Unzip the kit and run docker build to create the image.',
      'Run the container and publish its port.',
      'Send rows to the prediction route; the health route reports readiness.',
      README_NOTE,
    ],
  },
  {
    target: 'aws-ecs',
    label: 'AWS ECS',
    description: 'Task definition for Elastic Container Service on Fargate.',
    steps: [
      'Build the image and push it to Amazon ECR.',
      'Register the task definition from the kit with your image URI.',
      'Create a service behind a private load balancer.',
      README_NOTE,
    ],
  },
  {
    target: 'aws-sagemaker',
    label: 'AWS SageMaker',
    description: 'Container and model definition for a SageMaker endpoint.',
    steps: [
      'Push the image to Amazon ECR.',
      'Create a SageMaker model and endpoint configuration from the kit.',
      'Create the endpoint and invoke it through the runtime API.',
      README_NOTE,
    ],
  },
  {
    target: 'azure-containerapps',
    label: 'Azure Container Apps',
    description: 'Container image and manifest for Azure Container Apps.',
    steps: [
      'Push the image to Azure Container Registry.',
      'Create a Container Apps environment and app from the kit manifest.',
      'Restrict ingress to your virtual network or gateway.',
      README_NOTE,
    ],
  },
  {
    target: 'gcp-cloudrun',
    label: 'Google Cloud Run',
    description: 'Container image and service file for Cloud Run.',
    steps: [
      'Push the image to Artifact Registry.',
      'Deploy the service from the kit service file.',
      'Require authenticated invocations or front it with a gateway.',
      README_NOTE,
    ],
  },
  {
    target: 'kubernetes',
    label: 'Kubernetes',
    description: 'Deployment and Service manifests for any cluster.',
    steps: [
      'Push the image to a registry your cluster can pull from.',
      'Apply the kit manifests with kubectl.',
      'Expose the Service only inside the cluster or behind an ingress with auth.',
      README_NOTE,
    ],
  },
];

export const PLATFORM_OPTIONS = [
  ...KIT_TARGETS.map((k) => ({ value: k.target as string, label: k.label })),
  { value: 'other', label: 'Other' },
];

/** Python snippet wiring `pycaret-monitor` into a predict function. */
export function buildSdkSnippet(monitorUrl: string): string {
  return [
    'import os',
    'from pycaret_monitor import Monitor',
    '',
    'monitor = Monitor(',
    `    "${monitorUrl}",`,
    '    os.environ["PYCARET_MONITOR_KEY"],',
    ')',
    '',
    'def predict(row: dict):',
    '    pred = model.predict(row)',
    '    monitor.log(row, pred)  # never raises',
    '    return pred',
  ].join('\n');
}
