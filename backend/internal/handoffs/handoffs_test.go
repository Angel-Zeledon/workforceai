package handoffs

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/xreq"
)

func service() *xreq.Service { return &xreq.Service{Store: xreq.NewMemStore()} }

func allKeys() []string {
	var ks []string
	for _, p := range Presets() {
		ks = append(ks, p.Key)
	}
	return ks
}

func TestEveryPresetHasMandatoryFieldsAndUniqueKeys(t *testing.T) {
	seen := map[string]bool{}
	for _, p := range Presets() {
		if seen[p.Key] {
			t.Fatalf("duplicate preset %s", p.Key)
		}
		seen[p.Key] = true
		req, keys := 0, map[string]bool{}
		for _, f := range p.Fields {
			if f.Key == "" || f.Label == "" || keys[f.Key] {
				t.Fatalf("%s: field without key/label or repeated: %+v", p.Key, f)
			}
			keys[f.Key] = true
			if f.Required {
				req++
			}
		}
		if req < 2 {
			t.Errorf("%s has %d mandatory fields: a handoff with nothing mandatory is a chat message", p.Key, req)
		}
		if p.Dest == "" || p.Title == "" {
			t.Errorf("%s has no destination or title", p.Key)
		}
	}
	for _, dest := range []string{Finance, Legal, Operations} {
		n := 0
		for _, p := range Presets() {
			if p.Dest == dest {
				n++
			}
		}
		if n == 0 {
			t.Errorf("no form for %s", dest)
		}
	}
}

func TestInstallIsIdempotentAndPerReceivingOffice(t *testing.T) {
	ctx, s := context.Background(), service()
	first, err := Install(ctx, s, "o", "finanzas", "lead", []string{"credit_note", "refund"})
	if err != nil || len(first) != 2 {
		t.Fatalf("%v %v", err, first)
	}
	again, err := Install(ctx, s, "o", "finanzas", "lead", []string{"credit_note", "refund"})
	if err != nil || len(again) != 2 || again[0].ID != first[0].ID || again[1].ID != first[1].ID {
		t.Fatalf("installing twice must keep the same types: %v %v", err, again)
	}
	all, _ := s.Store.ListTypes(ctx, "o")
	if len(all) != 2 {
		t.Fatalf("duplicated: %d types", len(all))
	}
	// another department gets its own copy; the first one is untouched
	if other, err := Install(ctx, s, "o", "legal", "lead", []string{"credit_note"}); err != nil || other[0].ID == first[0].ID {
		t.Fatalf("each department owns its types: %v %v", err, other)
	}
	if _, err := Install(ctx, s, "o", "finanzas", "lead", []string{"no_existe"}); err == nil {
		t.Fatal("an unknown form must be refused")
	}
}

func TestSubmitEnforcesMandatoryFields(t *testing.T) {
	ctx, s := context.Background(), service()
	ts, err := Install(ctx, s, "o", "finanzas", "lead", allKeys())
	if err != nil {
		t.Fatal(err)
	}
	for _, ty := range ts {
		p, _ := Get(keyOf(ty.Title))
		// complete: every field answered
		full := map[string]string{}
		for _, f := range p.Fields {
			full[f.Key] = "dato"
		}
		if _, _, err := s.Submit(ctx, "o", xreq.SubmitInput{TypeID: ty.ID, FromOffice: "ventas", By: "u", Title: "Necesito esto", Values: full}); err != nil {
			t.Fatalf("%s complete: %v", p.Key, err)
		}
		// each mandatory field missing, one at a time: refused naming the field
		for _, f := range p.Fields {
			if !f.Required {
				continue
			}
			v := map[string]string{}
			for k, x := range full {
				v[k] = x
			}
			v[f.Key] = "   "
			_, _, err := s.Submit(ctx, "o", xreq.SubmitInput{TypeID: ty.ID, FromOffice: "ventas", By: "u", Title: "Necesito esto", Values: v})
			if err == nil || !strings.Contains(err.Error(), f.Label) {
				t.Fatalf("%s without %q must be refused naming it, got %v", p.Key, f.Label, err)
			}
		}
		// a handoff to the own department is not a handoff
		if _, _, err := s.Submit(ctx, "o", xreq.SubmitInput{TypeID: ty.ID, FromOffice: "finanzas", By: "u", Title: "x", Values: full}); err == nil {
			t.Fatalf("%s: same department must be refused", p.Key)
		}
	}
}

func keyOf(title string) string {
	for _, p := range Presets() {
		if p.Title == title {
			return p.Key
		}
	}
	return ""
}
