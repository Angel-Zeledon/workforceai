package drive_test

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/drive"
)

type fakeExternal struct {
	got  []drive.ExternalQuery
	hits []drive.ExternalHit
}

func (f *fakeExternal) SearchExternal(_ context.Context, _ string, q drive.ExternalQuery) ([]drive.ExternalHit, error) {
	f.got = append(f.got, q)
	return f.hits, nil
}

// fs.search adds the passages of the connected sources, each with its link, for the person the call works for.
func TestSearchAddsExternalPassagesWithTheirLinkForThePerson(t *testing.T) {
	e := newAgentEnv(t)
	ext := &fakeExternal{hits: []drive.ExternalHit{{Provider: "m365", Name: "Vacaciones.docx", Link: "https://contoso.sharepoint.com/v", Snippet: "los «dias» libres"}}}
	e.svc.SetExternal(ext)
	ctx := drive.WithRequester(e.ctx, "ana")
	r := e.fs.Run(ctx, "sales", "search", map[string]any{"query": "politica compartida"}, false)
	if !r.OK || !strings.Contains(r.Text, "https://contoso.sharepoint.com/v") || !strings.Contains(r.Text, "Vacaciones.docx") {
		t.Fatalf("the external passage is listed with its link: %+v", r)
	}
	if !strings.Contains(r.Text, "/Shared/politica.md") {
		t.Fatalf("and the drive's own results stay: %s", r.Text)
	}
	if len(ext.got) != 1 || ext.got[0].Person != "ana" || ext.got[0].Query != "politica compartida" {
		t.Fatalf("the question is asked for the person: %+v", ext.got)
	}
	if ds, ok := r.Data["external"].([]map[string]any); !ok || len(ds) != 1 {
		t.Fatalf("data: %+v", r.Data)
	}
}

func TestSearchWithNoMatchInTheDriveStillShowsExternalOnes(t *testing.T) {
	e := newAgentEnv(t)
	e.svc.SetExternal(&fakeExternal{hits: []drive.ExternalHit{{Provider: "google", Name: "Plan", Link: "https://drive.google.com/x", Snippet: "zzz"}}})
	r := e.fs.Run(drive.WithRequester(e.ctx, "ana"), "sales", "search", map[string]any{"query": "palabrainexistente"}, false)
	if !r.OK || strings.Contains(r.Text, "(no matches") || !strings.Contains(r.Text, "https://drive.google.com/x") {
		t.Fatalf("%+v", r)
	}
}

// A requester the drive cannot tell (a token, a link, another agent) never reads the company's other systems.
func TestSearchSkipsExternalForAnUnknownRequester(t *testing.T) {
	e := newAgentEnv(t)
	ext := &fakeExternal{hits: []drive.ExternalHit{{Provider: "m365", Name: "X", Link: "https://x", Snippet: "x"}}}
	e.svc.SetExternal(ext)
	r := e.fs.Run(drive.WithRequester(e.ctx, "token:abc"), "sales", "search", map[string]any{"query": "politica"}, false)
	if len(ext.got) != 0 || strings.Contains(r.Text, "https://x") {
		t.Fatalf("fails closed: %+v %+v", ext.got, r)
	}
}

func TestSearchWithoutAnExternalSourceIsUnchanged(t *testing.T) {
	e := newAgentEnv(t)
	r := e.fs.Run(e.ctx, "sales", "search", map[string]any{"query": "politica"}, false)
	if !r.OK || strings.Contains(r.Text, "external") {
		t.Fatalf("%+v", r)
	}
}
