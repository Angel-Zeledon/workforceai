import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { PipelineStudioList } from "./PipelineStudioList";

const getWsMock = vi.fn();
const getProjectMock = vi.fn();
const listSpecsMock = vi.fn();
const listExperimentsMock = vi.fn();
const listDataSourcesMock = vi.fn();
const profileMock = vi.fn();
const createSpecMock = vi.fn();
const listDatasetsMock = vi.fn();
const refreshDatasetMock = vi.fn();
const cloneMock = vi.fn();
const removeMock = vi.fn();
const saveTemplateMock = vi.fn();
const listTemplatesMock = vi.fn();
const createFromTemplateMock = vi.fn();

vi.mock("@/api/endpoints", () => ({
  workspacesApi: { get: (id: string) => getWsMock(id) },
  projectsApi: { get: (ws: string, id: string) => getProjectMock(ws, id) },
  pipelineSpecsApi: {
    listForProject: (id: string) => listSpecsMock(id),
    create: (id: string, body: unknown) => createSpecMock(id, body),
    clone: (id: string, body: unknown) => cloneMock(id, body),
    remove: (id: string) => removeMock(id),
    saveAsTemplate: (id: string, body: unknown) => saveTemplateMock(id, body),
  },
  pipelineTemplatesApi: {
    list: (ws: string) => listTemplatesMock(ws),
    remove: vi.fn(),
    createPipeline: (id: string, body: unknown) =>
      createFromTemplateMock(id, body),
  },
  experimentsApi: { list: (id: string) => listExperimentsMock(id) },
  dataSourcesApi: {
    list: (ws: string) => listDataSourcesMock(ws),
    profile: (id: string, n: number) => profileMock(id, n),
  },
  datasetsApi: {
    list: (id: string) => listDatasetsMock(id),
    refresh: (id: string) => refreshDatasetMock(id),
  },
}));

const navigateMock = vi.fn();
vi.mock("react-router-dom", async () => {
  const actual =
    await vi.importActual<typeof import("react-router-dom")>(
      "react-router-dom",
    );
  return { ...actual, useNavigate: () => navigateMock };
});

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter
        initialEntries={["/workspaces/ws-1/projects/proj-1/pipeline-studio"]}
      >
        <Routes>
          <Route
            path="/workspaces/:wsId/projects/:projectId/pipeline-studio"
            element={<PipelineStudioList />}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getWsMock.mockResolvedValue({
    id: "ws-1",
    name: "Demo",
    description: null,
    created_at: "",
    created_by: "u",
  });
  getProjectMock.mockResolvedValue({
    id: "proj-1",
    workspace_id: "ws-1",
    name: "Project 1",
    description: null,
    tags: [],
    created_at: "",
    created_by: "u",
  });
  listExperimentsMock.mockResolvedValue([]);
  listDataSourcesMock.mockResolvedValue([]);
  listTemplatesMock.mockResolvedValue([]);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("<PipelineStudioList>", () => {
  it("shows an empty state when there are no pipelines yet", async () => {
    listSpecsMock.mockResolvedValue([]);
    render(wrap());
    expect(await screen.findByText(/no pipelines yet/i)).toBeInTheDocument();
  });

  it("lists existing pipeline specs with their task pill and version", async () => {
    listSpecsMock.mockResolvedValue([
      {
        id: "spec-1",
        experiment_id: "exp-1",
        dataset_id: "ds-1",
        data_source_id: "src-1",
        name: "Churn recipe",
        family_id: "fam-1",
        version: 2,
        steps: [
          {
            id: "s1",
            type: "standard_scaler",
            columns: [],
            params: {},
            enabled: true,
          },
        ],
        model_selection: { mode: "single" },
        created_at: new Date().toISOString(),
        created_by: "u",
      },
    ]);
    listExperimentsMock.mockResolvedValue([
      {
        id: "exp-1",
        project_id: "proj-1",
        name: "pipeline-studio:Churn recipe",
        task: "classification",
        target: "churn",
        setup_params: {},
        data_source_id: null,
        created_at: "",
        created_by: "u",
        run_stats: {
          total: 0,
          succeeded: 0,
          failed: 0,
          cancelled: 0,
          running: 0,
          queued: 0,
          last_status: null,
          last_finished_at: null,
        },
      },
    ]);

    render(wrap());
    expect(await screen.findByText("Churn recipe")).toBeInTheDocument();
    expect(screen.getByText("classification")).toBeInTheDocument();
    expect(screen.getByText("v2")).toBeInTheDocument();
    expect(screen.getByText("1 step")).toBeInTheDocument();
  });

  it("creates a pipeline: snapshots the dataset if needed, creates the spec, and navigates", async () => {
    listSpecsMock.mockResolvedValue([]);
    listDataSourcesMock.mockResolvedValue([
      {
        id: "src-1",
        workspace_id: "ws-1",
        name: "iris.csv",
        kind: "csv_upload",
        description: null,
        config: {},
        created_at: "",
        created_by: "u",
      },
    ]);
    listDatasetsMock.mockResolvedValue([]);
    refreshDatasetMock.mockResolvedValue({ id: "dataset-1" });
    // After refresh, list() is called again in the mutation.
    listDatasetsMock
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([{ id: "dataset-1" }]);
    profileMock.mockResolvedValue({
      name: "iris.csv",
      shape: { rows: 10, cols: 2 },
      memory_bytes: 0,
      duplicates: 0,
      missing_total: 0,
      missing_pct: 0,
      type_counts: {},
      columns: [
        {
          name: "species",
          dtype: "object",
          kind: "categorical",
          missing: 0,
          missing_pct: 0,
          unique: 3,
          cardinality_pct: 0.3,
          is_constant: false,
          is_id_like: false,
          stats: null,
          histogram: [],
          top_values: [],
          sample_values: [],
        },
      ],
      correlations: null,
      warnings: [],
      sample: [],
    });
    createSpecMock.mockResolvedValue({
      id: "spec-new",
      experiment_id: "exp-new",
      dataset_id: "dataset-1",
      data_source_id: "src-1",
      name: "My pipeline",
      family_id: "fam-new",
      version: 1,
      steps: [],
      model_selection: { mode: "single" },
      created_at: new Date().toISOString(),
      created_by: "u",
    });

    const user = userEvent.setup();
    render(wrap());

    await user.click(
      await screen.findByRole("button", { name: /new pipeline/i }),
    );
    await user.type(screen.getByLabelText(/^name$/i), "My pipeline");
    await waitFor(() =>
      expect(
        screen.getByRole("option", { name: "iris.csv" }),
      ).toBeInTheDocument(),
    );
    await user.selectOptions(screen.getByLabelText(/dataset/i), "src-1");
    await waitFor(() =>
      expect(
        screen.getByRole("option", { name: "species" }),
      ).toBeInTheDocument(),
    );
    await user.selectOptions(
      screen.getByLabelText(/target column/i),
      "species",
    );
    await user.click(screen.getByRole("button", { name: /create pipeline/i }));

    await waitFor(() => expect(createSpecMock).toHaveBeenCalled());
    expect(createSpecMock).toHaveBeenCalledWith("proj-1", {
      name: "My pipeline",
      task: "classification",
      target_column: "species",
      dataset_id: "dataset-1",
      steps: [],
      model_selection: { mode: "single" },
    });
    await waitFor(() =>
      expect(navigateMock).toHaveBeenCalledWith(
        "/workspaces/ws-1/projects/proj-1/pipeline-studio/spec-new",
      ),
    );
  });

  const SPEC = {
    id: "spec-1",
    experiment_id: "exp-1",
    dataset_id: "ds-1",
    data_source_id: "src-1",
    name: "Churn recipe",
    family_id: "fam-1",
    version: 1,
    steps: [],
    model_selection: { mode: "single" },
    created_at: new Date().toISOString(),
    created_by: "u",
  };

  it("duplicates a pipeline", async () => {
    listSpecsMock.mockResolvedValue([SPEC]);
    cloneMock.mockResolvedValue({ ...SPEC, id: "spec-2" });
    render(wrap());
    await userEvent.click(
      await screen.findByRole("button", { name: /duplicate churn recipe/i }),
    );
    await userEvent.click(screen.getByRole("button", { name: /^duplicate$/i }));
    await waitFor(() =>
      expect(cloneMock).toHaveBeenCalledWith("spec-1", {
        name: null,
        dataset_id: null,
      }),
    );
  });

  it("deletes a pipeline after confirmation", async () => {
    listSpecsMock.mockResolvedValue([SPEC]);
    removeMock.mockResolvedValue(undefined);
    render(wrap());
    await userEvent.click(
      await screen.findByRole("button", { name: /delete churn recipe/i }),
    );
    await userEvent.click(screen.getByRole("button", { name: /^delete$/i }));
    await waitFor(() => expect(removeMock).toHaveBeenCalledWith("spec-1"));
  });

  it("saves a template and shows the gallery", async () => {
    listSpecsMock.mockResolvedValue([SPEC]);
    saveTemplateMock.mockResolvedValue({});
    listTemplatesMock.mockResolvedValue([
      {
        id: "t1",
        workspace_id: "ws-1",
        name: "Baseline recipe",
        description: null,
        task: "classification",
        steps: [],
        model_selection: { mode: "single" },
        created_at: "",
        created_by: "u",
      },
    ]);
    render(wrap());
    expect(await screen.findByText("Baseline recipe")).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: /save churn recipe as template/i }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: /save template/i }),
    );
    await waitFor(() =>
      expect(saveTemplateMock).toHaveBeenCalledWith("spec-1", { name: null }),
    );
  });
});
