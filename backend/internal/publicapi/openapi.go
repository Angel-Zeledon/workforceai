package publicapi

import (
	_ "embed"
	"net/http"
)

// OpenAPISpec is the OpenAPI 3.1 description of the public API (hand written; a test in internal/api walks the real router
// and fails when a route is missing from it or documented but not served).
//
//go:embed openapi.json
var OpenAPISpec []byte

// SpecHandler serves the spec (public: it describes the API, it holds no data).
func SpecHandler() http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		w.Header().Set("Cache-Control", "public, max-age=300")
		_, _ = w.Write(OpenAPISpec)
	})
}
