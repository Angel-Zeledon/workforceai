/** Test fixtures of the training pages (jobs, environments, packages). */
import type { ModelPackage, TrainingEnvironment, TrainingJob } from '@/api/training';

export function trainingJob(over: Partial<TrainingJob> = {}): TrainingJob {
  return {
    id: 'j1',
    workspace_id: 'ws-1',
    project_id: 'p1',
    name: 'resnet-finetune',
    status: 'running',
    source: { kind: 'git', repository_id: 'r1', ref: 'main', subdir: null },
    command: 'python train.py',
    environment: null,
    inputs: [],
    hyperparameters: {},
    env: {},
    connection_ids: [],
    resources: { cpu: null, memory_gb: null, gpu_count: 1, gpu_type: null },
    distribution: { kind: 'none', nodes: 1, processes_per_node: 1, master_port: 29500 },
    agent_ids: [],
    max_retries: 0,
    attempt: 1,
    timeout_seconds: 14400,
    tracking_run_id: null,
    register: null,
    package_id: null,
    registered_model_id: null,
    registered_model_version: null,
    gpu_hours: 2.5,
    error_code: null,
    error: null,
    retry_of: null,
    created_at: '2026-12-01T10:00:00Z',
    started_at: null,
    finished_at: null,
    created_by: 'u1',
    nodes: [],
    ...over,
  };
}

export function trainingEnvironment(over: Partial<TrainingEnvironment> = {}): TrainingEnvironment {
  return {
    id: 'e1',
    workspace_id: 'ws-1',
    name: 'pytorch',
    version: 1,
    kind: 'pip',
    python_version: '3.11',
    spec: 'torch==2.3.0',
    gpu: false,
    description: null,
    spec_hash: 'abc',
    archived_at: null,
    created_at: '2026-12-01T10:00:00Z',
    created_by: 'u1',
    jobs_using: 0,
    ...over,
  };
}

export function modelPackage(over: Partial<ModelPackage> = {}): ModelPackage {
  return {
    id: 'pkg-1',
    workspace_id: 'ws-1',
    name: 'churn',
    flavor: 'onnx',
    framework: 'onnx',
    framework_version: '1.16',
    signature: {
      inputs: [{ name: 'age', type: 'double' }],
      outputs: [{ name: 'score', type: 'double', shape: [-1, 1] }],
    },
    files: [{ path: 'model.onnx', size: 2048 }],
    size_bytes: 2048,
    sha256: 'f'.repeat(64),
    gpu: false,
    environment_id: null,
    origin: 'import',
    training_job_id: null,
    registered_model_id: 'm1',
    registered_model_version: 2,
    server_model_id: null,
    serving: { status: 'ready', agent_id: 'a1', agent_name: 'GPU box', gpu: false, job_id: 'sj1', error: null },
    created_at: '2026-12-01T10:00:00Z',
    created_by: 'u1',
    ...over,
  };
}
