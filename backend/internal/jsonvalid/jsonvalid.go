// Package jsonvalid checks JSON values against a JSON Schema (the inputSchema / outputSchema an MCP server declares, or a
// schema the platform declares for its own tools). It never reads a schema from the network or the disk: a $ref to
// anything outside the document is an error, so a server cannot make this process fetch an address.
package jsonvalid

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"
	"sync"

	"github.com/santhosh-tekuri/jsonschema/v6"
)

// MaxSchemaBytes bounds a schema (a larger one is not used).
const MaxSchemaBytes = 64 << 10

// maxMessages bounds the explanation.
const maxMessages = 5

// ErrNoSchema means there is nothing to validate against (no schema, or one that cannot be used).
var ErrNoSchema = errors.New("jsonvalid: no usable schema")

// Schema is a compiled schema.
type Schema struct{ s *jsonschema.Schema }

var (
	mu    sync.Mutex
	cache = map[[32]byte]*Schema{} // compiled schemas by content (a tool list repeats the same few)
)

// Compile compiles a schema document. A document that is empty, not an object, too large or not a valid schema is
// ErrNoSchema.
func Compile(raw []byte) (*Schema, error) {
	raw = bytes.TrimSpace(raw)
	if len(raw) == 0 || len(raw) > MaxSchemaBytes || string(raw) == "null" {
		return nil, ErrNoSchema
	}
	key := sha256.Sum256(raw)
	mu.Lock()
	if s, ok := cache[key]; ok {
		mu.Unlock()
		return s, nil
	}
	mu.Unlock()
	doc, err := jsonschema.UnmarshalJSON(bytes.NewReader(raw))
	if err != nil {
		return nil, ErrNoSchema
	}
	if _, ok := doc.(map[string]any); !ok {
		return nil, ErrNoSchema
	}
	c := jsonschema.NewCompiler()
	c.UseLoader(jsonschema.SchemeURLLoader{}) // nothing outside the document is ever loaded
	if err := c.AddResource("mem:///schema.json", doc); err != nil {
		return nil, ErrNoSchema
	}
	sch, err := c.Compile("mem:///schema.json")
	if err != nil {
		return nil, ErrNoSchema
	}
	s := &Schema{s: sch}
	mu.Lock()
	if len(cache) > 512 {
		cache = map[[32]byte]*Schema{}
	}
	cache[key] = s
	mu.Unlock()
	return s, nil
}

// Validate checks a Go value (as decoded from JSON) and returns plain sentences about what is wrong, empty when it is
// valid. Sentences name the field and say what was expected; they never carry the value itself (it may be a secret).
func (s *Schema) Validate(v any) []string {
	// the library wants JSON types (float64, string, map[string]any...): round-trip anything else
	b, err := json.Marshal(v)
	if err != nil {
		return []string{"los datos no se pueden leer como JSON"}
	}
	inst, err := jsonschema.UnmarshalJSON(bytes.NewReader(b))
	if err != nil {
		return []string{"los datos no se pueden leer como JSON"}
	}
	err = s.s.Validate(inst)
	if err == nil {
		return nil
	}
	var ve *jsonschema.ValidationError
	if !errors.As(err, &ve) {
		return []string{"los datos no cumplen el esquema"}
	}
	var out []string
	seen := map[string]bool{}
	var walk func(u jsonschema.OutputUnit)
	walk = func(u jsonschema.OutputUnit) {
		if len(u.Errors) == 0 && u.Error != nil {
			msg := describe(u.InstanceLocation, u.Error.String())
			if !seen[msg] {
				seen[msg] = true
				out = append(out, msg)
			}
		}
		for _, e := range u.Errors {
			walk(e)
		}
	}
	walk(*ve.BasicOutput())
	sort.Strings(out)
	if len(out) == 0 {
		out = []string{"los datos no cumplen el esquema"}
	}
	if len(out) > maxMessages {
		out = append(out[:maxMessages], fmt.Sprintf("y %d problemas más", len(out)-maxMessages))
	}
	return out
}

// describe turns a library message into a plain sentence about a field. The library's messages mention the expected
// shape and the kind of value found, never the value of a string, so they are safe to show.
func describe(loc, msg string) string {
	field := "los datos"
	if loc != "" {
		field = "el campo «" + strings.TrimPrefix(loc, "/") + "»"
	}
	msg = strings.TrimSpace(msg)
	switch {
	case strings.HasPrefix(msg, "missing property"):
		return field + " no trae un dato obligatorio (" + strings.TrimPrefix(msg, "missing properties ") + ")"
	case strings.HasPrefix(msg, "additional properties"):
		return field + " trae datos que no se esperaban (" + msg + ")"
	}
	return field + " no es válido: " + msg
}
