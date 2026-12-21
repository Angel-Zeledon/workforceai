// Package runtime is the HTTP client for the agent-runtime service.
package runtime

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/tracectx"
)

type Client struct {
	base  string
	http  *http.Client
	token string
	// policy returns the organization model policy to merge into every call
	// (allowed/preferred providers, per-role provider order and model). Optional.
	policy func(ctx context.Context) application.RuntimePolicy
	// piiMode returns what to do with national and bank identifiers for the request's office ("" = the default:
	// hidden from the model). Sent as pii_mode on every call; the task and chat requests also carry it in house_rules.
	piiMode func(ctx context.Context) string
	// guard returns the data-protection fields of the request's company and office (mandatory zero retention, contract
	// attestations, allowed regions, region of each provider), merged into every call. The runtime applies them to EVERY candidate
	// provider, fallbacks included. Optional.
	guard func(ctx context.Context) map[string]any
	// dlpRules returns the data-protection rules of the request's department compiled for the model path (nil = none;
	// ok=false = the rules could not be read: the call is not made, fail closed). Sent as dlp_rules.
	dlpRules func(ctx context.Context) (map[string]any, bool)
	// access returns which models the department of the account that asks may use (agentID: the assistant of the call, "" =
	// none). Sent as model_access on every call that reaches a model; the runtime holds every candidate to all of them.
	access func(ctx context.Context, agentID string) []application.ModelAccessRule
}

// WithModelAccess installs the source of the department model rules (application.ModelPolicyService.AccessFor).
func (c *Client) WithModelAccess(fn func(ctx context.Context, agentID string) []application.ModelAccessRule) *Client {
	c.access = fn
	return c
}

// WithDLPRules installs the source of the department's data-protection rules, applied by the runtime to what goes to the model.
func (c *Client) WithDLPRules(fn func(ctx context.Context) (map[string]any, bool)) *Client {
	c.dlpRules = fn
	return c
}

// New creates a client. Per-call deadlines come from the caller's context.
func New(baseURL string) *Client {
	return &Client{base: strings.TrimRight(baseURL, "/"), http: &http.Client{Timeout: 5 * time.Minute}}
}

// WithToken sets the shared secret sent as "Authorization: Bearer" (RUNTIME_TOKEN).
func (c *Client) WithToken(token string) *Client { c.token = strings.TrimSpace(token); return c }

// WithPolicy installs the source of the organization model policy, applied to
// every runtime call (the tenant comes from the context).
func (c *Client) WithPolicy(fn func(ctx context.Context) application.RuntimePolicy) *Client {
	c.policy = fn
	return c
}

// WithPIIMode installs the source of the personal-data mode of the request's office.
func (c *Client) WithPIIMode(fn func(ctx context.Context) string) *Client {
	c.piiMode = fn
	return c
}

// WithDataGuard installs the source of the data-protection fields (zero retention and regions) of the request's company and office.
func (c *Client) WithDataGuard(fn func(ctx context.Context) map[string]any) *Client {
	c.guard = fn
	return c
}

// body marshals a request and merges the organization model policy and the personal-data mode into it.
func (c *Client) body(ctx context.Context, path string, in any) ([]byte, error) {
	raw, err := json.Marshal(in)
	if err != nil || (c.policy == nil && c.piiMode == nil && c.guard == nil && c.dlpRules == nil && c.access == nil) {
		return raw, err
	}
	var access []application.ModelAccessRule
	if c.access != nil && path != "/v1/estimate" && path != "/v1/provider-test" {
		access = c.access(ctx, agentOf(raw))
		ctx = application.WithModelAccess(ctx, access) // the policy sends the credentials of the models they allow
	}
	var p application.RuntimePolicy
	if c.policy != nil {
		p = c.policy(ctx)
	}
	if path == "/v1/estimate" || path == "/v1/provider-test" { // no model call of the org's, or it carries its own key
		p.ProviderCredentials, p.ByoOnly = nil, false
	}
	mode := ""
	if c.piiMode != nil {
		mode = c.piiMode(ctx)
	}
	var guard map[string]any
	if c.guard != nil && path != "/v1/estimate" {
		guard = c.guard(ctx)
	}
	var rules map[string]any
	if c.dlpRules != nil && path != "/v1/estimate" && path != "/v1/provider-test" {
		r, ok := c.dlpRules(ctx)
		if !ok {
			return nil, errors.New("las reglas de protección de datos no se pudieron leer: la solicitud no se envió al modelo")
		}
		rules = r
	}
	if p.Empty() && mode == "" && len(guard) == 0 && len(rules) == 0 && c.access == nil {
		return raw, nil
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(raw, &m); err != nil {
		return raw, nil // not an object: send as is
	}
	delete(m, "model_access") // only the server says which models a department may use
	if len(access) > 0 {
		aj, err := json.Marshal(access)
		if err != nil {
			return nil, err
		}
		m["model_access"] = aj
	}
	for k, v := range guard { // after the request's own fields: the company's rule is never overridden by the caller's body
		if vj, err := json.Marshal(v); err == nil {
			m[k] = vj
		}
	}
	if len(rules) > 0 {
		if rj, err := json.Marshal(rules); err == nil {
			m["dlp_rules"] = rj
		}
	}
	if mode != "" {
		if mj, err := json.Marshal(mode); err == nil {
			m["pii_mode"] = mj
		}
	}
	if p.Empty() {
		return json.Marshal(m)
	}
	extra, err := json.Marshal(p)
	if err != nil {
		return nil, err
	}
	var add map[string]json.RawMessage
	if err := json.Unmarshal(extra, &add); err != nil {
		return nil, err
	}
	for k, v := range add {
		m[k] = v
	}
	delete(m, "cache_scope") // never taken from a caller's body
	if scope := cacheScope(ctx, p, m); scope != "" {
		if sj, err := json.Marshal(scope); err == nil {
			m["cache_scope"] = sj
		}
	}
	return json.Marshal(m)
}

// agentOf is the id of the assistant a request body is for ("" = none).
func agentOf(raw []byte) string {
	var b struct {
		Agent struct {
			ID string `json:"id"`
		} `json:"agent"`
	}
	_ = json.Unmarshal(raw, &b)
	return b.Agent.ID
}

// cacheScope is the key the runtime's semantic cache is sealed by: organization + department + agent + the person who
// asks (the files and memory an agent may read depend on that person, so two people never share an entry). Built only
// when the organization turned the cache on; when any part is unknown there is no scope and so no cache (fail closed).
func cacheScope(ctx context.Context, p application.RuntimePolicy, body map[string]json.RawMessage) string {
	sc, _ := p.Gateway["semantic_cache"].(map[string]any)
	if sc == nil || sc["enabled"] != true {
		return ""
	}
	org, office, actor := application.OrgFrom(ctx, ""), application.RequestOfficeFrom(ctx), application.ActorFrom(ctx, "")
	if org == "" || actor == "" || office == "" {
		return ""
	}
	var agent struct {
		ID string `json:"id"`
	}
	if raw, ok := body["agent"]; ok {
		_ = json.Unmarshal(raw, &agent)
	}
	sum := sha256.Sum256([]byte(strings.Join([]string{org, office, agent.ID, actor}, "\x1f")))
	return hex.EncodeToString(sum[:])
}

var (
	_ application.Runtime      = (*Client)(nil)
	_ application.Estimator    = (*Client)(nil)
	_ application.ChatRuntime  = (*Client)(nil)
	_ application.Reviewer     = (*Client)(nil)
	_ application.SplitRuntime = (*Client)(nil)

	_ application.CounterargumentRuntime = (*Client)(nil)
	_ application.DebateRuntime          = (*Client)(nil)
	_ application.LLMTester              = (*Client)(nil)
)

func (c *Client) do(ctx context.Context, method, path string, in, out any) error {
	var body io.Reader
	if in != nil {
		raw, err := c.body(ctx, path, in)
		if err != nil {
			return err
		}
		body = bytes.NewReader(raw)
	}
	req, err := http.NewRequestWithContext(ctx, method, c.base+path, body)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	tracectx.Inject(req) // W3C traceparent: the runtime logs it and the audit record of the execution carries the same trace id
	if c.token != "" {
		req.Header.Set("Authorization", "Bearer "+c.token)
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return fmt.Errorf("runtime %s: %w", path, err)
	}
	defer resp.Body.Close()
	data, err := io.ReadAll(io.LimitReader(resp.Body, 8<<20))
	if err != nil {
		return fmt.Errorf("runtime %s: %w", path, err)
	}
	if resp.StatusCode/100 != 2 {
		return parseRuntimeError(path, resp.StatusCode, data)
	}
	if out == nil {
		return nil
	}
	if err := json.Unmarshal(data, out); err != nil {
		return fmt.Errorf("runtime %s: invalid response: %w", path, err)
	}
	return nil
}

func (c *Client) Plan(ctx context.Context, in application.PlanRequest) (out application.PlanResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/plan", in, &out)
	return
}

// PlanPhases implements application.HierarchicalPlanner (POST /v1/plan-phases).
func (c *Client) PlanPhases(ctx context.Context, in application.PlanPhasesRequest) (out application.PlanPhasesResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/plan-phases", in, &out)
	return
}

// PlanPhase implements application.HierarchicalPlanner (POST /v1/plan-phase).
func (c *Client) PlanPhase(ctx context.Context, in application.PlanPhaseRequest) (out application.PlanPhaseResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/plan-phase", in, &out)
	return
}

// Replan implements application.Replanner (POST /v1/replan).
func (c *Client) Replan(ctx context.Context, in application.ReplanRequest) (out application.ReplanResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/replan", in, &out)
	return
}

func (c *Client) RunTask(ctx context.Context, in application.RunTaskRequest) (out application.RunTaskResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/run-task", in, &out)
	return
}

func (c *Client) Consult(ctx context.Context, in application.ConsultRequest) (out application.ConsultResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/consult", in, &out)
	return
}

func (c *Client) Synthesize(ctx context.Context, in application.SynthesizeRequest) (out application.SynthesizeResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/synthesize", in, &out)
	return
}

// Review implements application.Reviewer (POST /v1/review).
func (c *Client) Review(ctx context.Context, in application.ReviewRequest) (out application.ReviewResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/review", in, &out)
	return
}

// Counterargument implements application.CounterargumentRuntime (POST /v1/counterargument).
func (c *Client) Counterargument(ctx context.Context, in application.CounterargumentRequest) (out application.CounterargumentResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/counterargument", in, &out)
	return
}

// Debate implements application.DebateRuntime (POST /v1/debate): one bounded team debate (B5).
func (c *Client) Debate(ctx context.Context, in application.DebateRequest) (out application.DebateResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/debate", in, &out)
	return
}

// Estimate implements application.Estimator (POST /v1/estimate).
func (c *Client) Estimate(ctx context.Context, in application.EstimateRequest) (out application.EstimateResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/estimate", in, &out)
	return
}

// Split implements application.SplitRuntime (POST /v1/split): is the request worth dividing into helpers.
func (c *Client) Split(ctx context.Context, in application.SplitRequest) (out application.SplitResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/split", in, &out)
	return
}

// Route implements application.ChatRuntime (POST /v1/route).
func (c *Client) Route(ctx context.Context, in application.RouteRequest) (out application.RouteResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/route", in, &out)
	return
}

// ChatReply implements application.ChatRuntime (POST /v1/chat-reply).
func (c *Client) ChatReply(ctx context.Context, in application.ChatReplyRequest) (out application.ChatReplyResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/chat-reply", in, &out)
	return
}

// Summarize implements application.SummaryRuntime (POST /v1/summarize).
func (c *Client) Summarize(ctx context.Context, in application.SummarizeRequest) (out application.SummarizeResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/summarize", in, &out)
	return
}

// OCR implements application.OCRRuntime (POST /v1/ocr): structured reading of page images. The data policy, regions
// and zero retention of the department travel with the body like in every other model call.
func (c *Client) OCR(ctx context.Context, in application.OCRRequest) (out application.OCRResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/ocr", in, &out)
	return
}

// Extract implements application.ExtractRuntime (POST /v1/extract): the values of a schema out of a document, through the
// same provider policy as every call.
func (c *Client) Extract(ctx context.Context, in application.ExtractRequest) (out application.ExtractResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/extract", in, &out)
	return
}

// Transcribe implements application.TranscribeRuntime (POST /v1/transcribe): dictation through the provider policy. The
// audio travels in this request only; it is never logged here (a failed call keeps only the response body, truncated).
func (c *Client) Transcribe(ctx context.Context, in application.TranscribeRequest) (out application.TranscribeResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/transcribe", in, &out)
	return
}

// Speak implements application.SpeakRuntime (POST /v1/speak): voice mode, text to speech through the provider policy.
func (c *Client) Speak(ctx context.Context, in application.SpeakRequest) (out application.SpeakResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/speak", in, &out)
	return
}

// AssistPlan implements application.AssistRuntime (POST /v1/assist-plan): the interface assistant's proposal.
func (c *Client) AssistPlan(ctx context.Context, in application.AssistPlanRequest) (out application.AssistPlanResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/assist-plan", in, &out)
	return
}

// ContextSizes implements application.ContextSizeRuntime (POST /v1/context-sizes).
func (c *Client) ContextSizes(ctx context.Context, in application.RunTaskRequest) (out application.ContextSizesResponse, err error) {
	err = c.do(ctx, http.MethodPost, "/v1/context-sizes", in, &out)
	return
}

func (c *Client) Health(ctx context.Context) (string, error) {
	var h struct {
		Status string `json:"status"`
		Mode   string `json:"mode"`
	}
	if err := c.do(ctx, http.MethodGet, "/healthz", nil, &h); err != nil {
		return "", err
	}
	return h.Mode, nil
}

// ExternalEndpoint is a model endpoint of the runtime outside the customer's perimeter (host only, never a key).
type ExternalEndpoint struct {
	Provider string `json:"provider"`
	Host     string `json:"host"`
}

// ExternalEndpoints asks the runtime which of its configured model endpoints are not local, and whether it runs in offline
// mode (modo sin conexion). An unreachable runtime returns an error: the caller says so instead of reporting "clean".
func (c *Client) ExternalEndpoints(ctx context.Context) (list []ExternalEndpoint, offline bool, err error) {
	var h struct {
		Offline  bool               `json:"offline_mode"`
		External []ExternalEndpoint `json:"external_endpoints"`
	}
	if err := c.do(ctx, http.MethodGet, "/healthz", nil, &h); err != nil {
		return nil, false, err
	}
	return h.External, h.Offline, nil
}

// Providers reports which model providers the runtime has credentials for
// (never the keys) and the one it uses first (DeepSeek when its key is present,
// otherwise Anthropic).
func (c *Client) Providers(ctx context.Context) (configured []string, def string, err error) {
	var h struct {
		Configured []string `json:"configured_providers"`
		Default    string   `json:"default_provider"`
	}
	if err := c.do(ctx, http.MethodGet, "/healthz", nil, &h); err != nil {
		return nil, "", err
	}
	return h.Configured, h.Default, nil
}

// Models are the models configured in the installation, and whether each one runs inside the company's network.
func (c *Client) Models(ctx context.Context) ([]application.ModelChoice, error) {
	var h struct {
		Models []application.ModelChoice `json:"configured_models"`
	}
	if err := c.do(ctx, http.MethodGet, "/healthz", nil, &h); err != nil {
		return nil, err
	}
	return h.Models, nil
}

// InstallRouting reports what the installation (the runtime's environment) sets for model routing: the model per tier and
// provider, the provider order and the adaptive-routing default. It is the value an organization's own choice replaces.
func (c *Client) InstallRouting(ctx context.Context) (application.InstallRouting, error) {
	var h struct {
		Routing application.InstallRouting `json:"routing"`
	}
	if err := c.do(ctx, http.MethodGet, "/healthz", nil, &h); err != nil {
		return application.InstallRouting{}, err
	}
	return h.Routing, nil
}

// TestProvider implements application.LLMTester (POST /v1/provider-test): one tiny real call with the
// organization's key. The key travels only on this internal hop and is never logged.
func (c *Client) TestProvider(ctx context.Context, cred application.RuntimeCredential) (application.LLMTestResult, error) {
	var out application.LLMTestResult
	ctx, cancel := context.WithTimeout(ctx, 45*time.Second)
	defer cancel()
	err := c.do(ctx, http.MethodPost, "/v1/provider-test", map[string]any{"credential": cred}, &out)
	return out, err
}

// parseRuntimeError turns a non-2xx answer into a typed *application.RuntimeError. The machine code comes from
// the JSON body ({"detail": {"code": "...", ...}}, FastAPI's shape); the body's text is never matched.
func parseRuntimeError(path string, status int, data []byte) error {
	e := &application.RuntimeError{Path: path, Status: status, Body: truncate(string(data), 300)}
	var b struct {
		Detail struct {
			Code         string  `json:"code"`
			KeySource    string  `json:"key_source"`
			Ref          string  `json:"ref"`
			RetryAfterS  float64 `json:"retry_after_s"`
			EstimatedUSD float64 `json:"estimated_usd"`
			AllowanceUSD float64 `json:"allowance_usd"`
		} `json:"detail"`
	}
	if json.Unmarshal(data, &b) == nil {
		e.Code, e.EstimatedUSD, e.AllowanceUSD = b.Detail.Code, b.Detail.EstimatedUSD, b.Detail.AllowanceUSD
		e.KeySource, e.Ref, e.RetryAfterS = b.Detail.KeySource, b.Detail.Ref, b.Detail.RetryAfterS
	}
	return e
}

func truncate(s string, n int) string {
	if len(s) > n {
		return s[:n] + "..."
	}
	return s
}
