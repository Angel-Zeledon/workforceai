package postgres

import (
	"context"
	"reflect"
	"testing"

	"aiworkforce/backend/internal/application"
)

// Migration 1670: which models each department may use, isolated per organization.
func TestDeptModelAccessStorePg(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := env.Store
	list := application.ModelAccessRule{Mode: "list", Models: []string{"openai/gpt-4.1", "ollama/*"}}
	for _, r := range []application.ModelAccessRule{{Mode: "local"}, list} { // the second replaces the first
		if err := st.PutDeptModelAccess(ctx, "org-a", "legal", r, "admin"); err != nil {
			t.Fatal(err)
		}
	}
	if err := st.PutDeptModelAccess(ctx, "org-b", "legal", application.ModelAccessRule{Mode: "local"}, "admin"); err != nil {
		t.Fatal(err)
	}
	a, err := st.ListDeptModelAccess(ctx, "org-a")
	if err != nil || !reflect.DeepEqual(a, map[string]application.ModelAccessRule{"legal": list}) {
		t.Fatalf("org-a = %+v %v", a, err)
	}
	b, err := st.ListDeptModelAccess(ctx, "org-b")
	if err != nil || !reflect.DeepEqual(b, map[string]application.ModelAccessRule{"legal": {Mode: "local"}}) {
		t.Fatalf("org-b = %+v %v", b, err)
	}
	if err := st.PutDeptModelAccess(ctx, "org-a", "x", application.ModelAccessRule{Mode: "deny"}, "admin"); err == nil {
		t.Fatal("an internal mode was stored")
	}
	if err := st.DeleteDeptModelAccess(ctx, "org-a", "legal"); err != nil {
		t.Fatal(err)
	}
	if a, _ := st.ListDeptModelAccess(ctx, "org-a"); len(a) != 0 {
		t.Fatalf("after delete: %+v", a)
	}
	if b, _ := st.ListDeptModelAccess(ctx, "org-b"); len(b) != 1 {
		t.Fatal("deleting in org-a touched org-b")
	}
}
