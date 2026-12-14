package publicapi

import (
	"encoding/json"
	"net/http"
	"strings"
)

// Sandbox answers the calls of a sandbox key (aiwk_test_…) with SAMPLE data. It never reads or writes anything of the
// organization: a company can build and test an integration without touching real work, and a leaked test key exposes
// nothing. The shapes are those of the real endpoints (the OpenAPI spec describes both).

const apiPrefix = "/api/public/v1"

func jsonOut(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("X-Sandbox", "true")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func denied(w http.ResponseWriter, scope string) {
	jsonOut(w, http.StatusForbidden, map[string]string{"error": "the key lacks the scope " + scope, "code": "insufficient_scope"})
}

// Sandbox serves one request. granted are the scopes of the key.
func Sandbox(w http.ResponseWriter, r *http.Request, granted []string) {
	path := strings.TrimPrefix(r.URL.Path, apiPrefix)
	need := func(scope string) bool {
		if HasScope(granted, scope) {
			return true
		}
		denied(w, scope)
		return false
	}
	switch {
	case r.Method == http.MethodGet && path == "/agents":
		if need(ScopeAgentsRead) {
			jsonOut(w, 200, map[string]any{"items": []map[string]any{
				{"id": "sample-ap", "name": "Lucía (muestra)", "role": "Cuentas por pagar", "department": "Contabilidad"},
				{"id": "sample-hr", "name": "Marco (muestra)", "role": "Selección", "department": "RR. HH."},
			}})
		}
	case r.Method == http.MethodGet && path == "/requests":
		if need(ScopeRequestsRead) {
			jsonOut(w, 200, map[string]any{"items": []map[string]any{sampleRequest}})
		}
	case r.Method == http.MethodGet && strings.HasPrefix(path, "/requests/") && strings.HasSuffix(path, "/trace"):
		if need(ScopeTracesRead) {
			jsonOut(w, 200, map[string]any{"trace": map[string]any{"request_id": "sample-req-1", "steps": []map[string]any{
				{"kind": "request", "text": "Registrar la factura 123 de Proveedor Demo"},
				{"kind": "route", "agent": "Lucía (muestra)", "text": "Cuentas por pagar atiende facturas de proveedores"},
				{"kind": "deliverable", "text": "Factura registrada (muestra)"}}}, "access": "own"})
		}
	case r.Method == http.MethodGet && strings.HasPrefix(path, "/requests/"):
		if need(ScopeRequestsRead) {
			jsonOut(w, 200, sampleRequest)
		}
	case r.Method == http.MethodPost && path == "/requests":
		if need(ScopeRequestsWrite) {
			jsonOut(w, http.StatusAccepted, map[string]string{"request_id": "sample-req-1"})
		}
	case r.Method == http.MethodPost && path == "/chat":
		if need(ScopeChatWrite) {
			jsonOut(w, 200, map[string]any{"status": "answered", "agent": "Lucía (muestra)", "answer": "Esta es una respuesta de muestra del entorno de pruebas.",
				"sources": []string{"factura-123.pdf"}, "request_id": "sample-req-1"})
		}
	case r.Method == http.MethodGet && (path == "/deliverables" || path == "/reports"):
		if need(ScopeDeliverablesRd) {
			jsonOut(w, 200, map[string]any{"items": []map[string]any{sampleDeliverable}})
		}
	case r.Method == http.MethodGet && (strings.HasPrefix(path, "/deliverables/") || strings.HasPrefix(path, "/reports/")):
		if need(ScopeDeliverablesRd) {
			jsonOut(w, 200, sampleDeliverable)
		}
	case r.Method == http.MethodGet && path == "/files":
		if need(ScopeFilesRead) {
			jsonOut(w, 200, map[string]any{"items": []map[string]any{{"id": "sample-file-1", "name": "muestra.pdf", "mime": "application/pdf", "size": 1024}}})
		}
	case r.Method == http.MethodPost && path == "/files":
		if need(ScopeFilesWrite) {
			jsonOut(w, http.StatusCreated, map[string]any{"id": "sample-file-2", "name": "subido-de-muestra.txt"})
		}
	case r.Method == http.MethodGet && path == "/approvals":
		if need(ScopeApprovalsDecide) {
			jsonOut(w, 200, map[string]any{"items": []map[string]any{{"id": "sample-approval-1", "title": "Pagar factura 123 (muestra)", "risk": "medium", "status": "pending"}}})
		}
	case r.Method == http.MethodPost && strings.HasPrefix(path, "/approvals/") && strings.HasSuffix(path, "/decision"):
		if need(ScopeApprovalsDecide) {
			jsonOut(w, 200, map[string]any{"id": "sample-approval-1", "status": "approved"})
		}
	case r.Method == http.MethodGet && path == "/usage":
		if need(ScopeUsageRead) {
			jsonOut(w, 200, map[string]any{"currency": "USD", "total_usd": 12.34, "requests": 42, "sample": true})
		}
	default:
		jsonOut(w, http.StatusNotFound, map[string]string{"error": "this endpoint has no sandbox sample", "code": "not_found"})
	}
}

var sampleRequest = map[string]any{"id": "sample-req-1", "text": "Registrar la factura 123 de Proveedor Demo", "status": "done"}

var sampleDeliverable = map[string]any{"id": "sample-del-1", "request_id": "sample-req-1", "title": "Factura registrada (muestra)", "content": "Contenido de muestra."}
