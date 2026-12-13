package jsonvalid

import (
	"strings"
	"testing"
)

const invoiceSchema = `{"type":"object","required":["id","amount"],"additionalProperties":false,
	"properties":{"id":{"type":"string","pattern":"^INV-[0-9]+$"},"amount":{"type":"number","minimum":0},"note":{"type":"string","maxLength":10}}}`

func TestValidate(t *testing.T) {
	s, err := Compile([]byte(invoiceSchema))
	if err != nil {
		t.Fatal(err)
	}
	ok := map[string]any{"id": "INV-1", "amount": 10.5}
	if p := s.Validate(ok); len(p) != 0 {
		t.Fatalf("valid refused: %v", p)
	}
	bad := []map[string]any{
		{"id": "INV-1"},                             // missing amount
		{"id": "INV-1", "amount": "10"},             // wrong type
		{"id": "x", "amount": 1},                    // pattern
		{"id": "INV-1", "amount": -1},               // minimum
		{"id": "INV-1", "amount": 1, "extra": true}, // additional property
		{"id": "INV-1", "amount": 1, "note": "0123456789ABC"},
	}
	for i, b := range bad {
		p := s.Validate(b)
		if len(p) == 0 {
			t.Errorf("case %d accepted", i)
			continue
		}
		for _, line := range p {
			if strings.Contains(line, "0123456789ABC") {
				t.Errorf("the explanation repeats the value: %s", line)
			}
		}
	}
}

func TestNoUsableSchema(t *testing.T) {
	for _, raw := range []string{"", "null", "[]", "not json", `"x"`, `{"type":"nonsense"}`, `{"$ref":"http://169.254.169.254/latest/meta-data"}`,
		`{"$ref":"file:///etc/passwd"}`, `{"properties":{"a":{"$ref":"https://evil.example/s.json"}}}`} {
		if _, err := Compile([]byte(raw)); err == nil {
			t.Errorf("%q must not compile (nothing is ever loaded from outside)", raw)
		}
	}
	if _, err := Compile([]byte(`{"description":"` + strings.Repeat("x", MaxSchemaBytes) + `"}`)); err == nil {
		t.Error("an oversized schema must not be used")
	}
}

func TestLocalRefsAndComposition(t *testing.T) {
	s, err := Compile([]byte(`{"$defs":{"money":{"type":"number","minimum":0}},"type":"object","properties":{"a":{"$ref":"#/$defs/money"},
		"b":{"oneOf":[{"type":"string"},{"type":"integer"}]}}}`))
	if err != nil {
		t.Fatal(err)
	}
	if p := s.Validate(map[string]any{"a": 1, "b": "x"}); len(p) != 0 {
		t.Fatalf("%v", p)
	}
	if p := s.Validate(map[string]any{"a": -1}); len(p) == 0 {
		t.Fatal("a local $ref must be enforced")
	}
	if p := s.Validate(map[string]any{"b": true}); len(p) == 0 {
		t.Fatal("oneOf must be enforced")
	}
}
