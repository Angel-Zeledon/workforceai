package localonly

import (
	"context"
	"errors"
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/objstore"
)

type world struct {
	svc *Service
	d   *drive.Service
	st  *MemStore
	ctx context.Context
}

func newWorld(t *testing.T) *world {
	t.Helper()
	st := NewMemStore()
	d := drive.New(drive.Config{Store: drive.NewMemStore(), Objects: objstore.NewMemory(), OrgID: "org"})
	svc := &Service{Store: st, Drive: d}
	d.SetGuard(svc)
	return &world{svc: svc, d: d, st: st, ctx: application.WithOrg(context.Background(), "org")}
}

func (w *world) write(t *testing.T, ctx context.Context, path, text string) drive.File {
	t.Helper()
	r, err := w.d.Write(ctx, drive.Human("ana"), drive.WriteInput{Path: path, Data: []byte(text)})
	if err != nil {
		t.Fatal(err)
	}
	return r.File
}

func (w *world) mark(t *testing.T, path string) drive.Folder {
	t.Helper()
	f, err := w.d.FolderByPath(w.ctx, path)
	if err != nil {
		t.Fatal(err)
	}
	if err := w.svc.SetFolder(w.ctx, "org", f.ID, true, "admin"); err != nil {
		t.Fatal(err)
	}
	return f
}

func chat(id string) application.Work {
	return application.Work{Kind: application.WorkConversation, ID: id}
}
func req(id string) application.Work { return application.Work{Kind: application.WorkRequest, ID: id} }

func TestSubfolderInheritsTheMark(t *testing.T) {
	w := newWorld(t)
	deep := w.write(t, w.ctx, "/Shared/Despidos/2026/caso.md", "secreto")
	other := w.write(t, w.ctx, "/Shared/Despidos viejos/menu.md", "público")
	w.mark(t, "/Shared/Despidos")
	if !w.svc.FileMarked(w.ctx, "org", deep) {
		t.Error("a file two levels below is not protected")
	}
	if w.svc.FileMarked(w.ctx, "org", other) {
		t.Error("a folder whose name starts the same is protected")
	}
}

func TestReadingAMarkedFileMarksTheConversation(t *testing.T) {
	w := newWorld(t)
	secret := w.write(t, w.ctx, "/Shared/Despidos/caso.md", "secreto")
	plain := w.write(t, w.ctx, "/Shared/menu.md", "público")
	w.mark(t, "/Shared/Despidos")
	c := application.WithWork(w.ctx, chat("c1"))
	if _, err := w.d.ReadText(c, plain, 0, 0, 0); err != nil || w.svc.Local(c, "org") {
		t.Fatalf("an ordinary file marks the chat (%v)", err)
	}
	if _, err := w.d.ReadText(c, secret, 0, 0, 0); err != nil {
		t.Fatal(err)
	}
	if !w.svc.Local(application.WithWork(w.ctx, chat("c1")), "org") {
		t.Error("the next message of the chat may leave the company")
	}
	if w.svc.Local(application.WithWork(w.ctx, chat("c2")), "org") {
		t.Error("another chat was marked")
	}
}

func TestCallsOfUnknownWorkStayLocalOnceAFolderIsMarked(t *testing.T) {
	w := newWorld(t)
	w.write(t, w.ctx, "/Shared/Despidos/caso.md", "secreto")
	if w.svc.Local(w.ctx, "org") {
		t.Fatal("a company with no marked folder is limited")
	}
	w.mark(t, "/Shared/Despidos")
	if !w.svc.Local(w.ctx, "org") {
		t.Error("nobody knows what this call carries: it must stay inside")
	}
}

func TestWorkBornFromMarkedWorkIsMarked(t *testing.T) {
	w := newWorld(t)
	secret := w.write(t, w.ctx, "/Shared/Despidos/caso.md", "secreto")
	w.mark(t, "/Shared/Despidos")
	c := application.WithWork(w.ctx, chat("c1"))
	if _, err := w.d.ReadText(c, secret, 0, 0, 0); err != nil {
		t.Fatal(err)
	}
	if added, err := w.svc.Follow(c, "org", req("r1")); err != nil || !added {
		t.Fatalf("follow = %v, %v", added, err)
	}
	if !w.svc.Local(application.WithWork(w.ctx, req("r1")), "org") {
		t.Error("the request may leave the company after a restart")
	}
	if err := w.svc.Release(w.ctx, "org", chat("c1")); err != nil {
		t.Fatal(err)
	}
	if w.svc.Local(application.WithWork(w.ctx, chat("c1")), "org") {
		t.Error("a new conversation keeps the old mark")
	}
}

func TestFilesWrittenByMarkedWorkAreMarked(t *testing.T) {
	w := newWorld(t)
	secret := w.write(t, w.ctx, "/Shared/Despidos/caso.md", "secreto")
	old := w.write(t, w.ctx, "/Shared/resumen.md", "nada")
	w.mark(t, "/Shared/Despidos")
	r := application.WithWork(w.ctx, req("r1"))
	before := w.write(t, r, "/Shared/antes.md", "todavía nada")
	if _, err := w.d.ReadText(r, secret, 0, 0, 0); err != nil {
		t.Fatal(err)
	}
	after := w.write(t, r, "/Shared/nuevo.md", "el resumen")
	w.write(t, r, "/Shared/resumen.md", "el resumen")
	if w.svc.FileMarked(w.ctx, "org", before) {
		t.Error("a file written before reading is protected")
	}
	if !w.svc.FileMarked(w.ctx, "org", after) || !w.svc.FileMarked(w.ctx, "org", old) {
		t.Error("what marked work wrote is not protected (new file, new version)")
	}
}

func TestMovingAFileOutKeepsTheMark(t *testing.T) {
	w := newWorld(t)
	f := w.write(t, w.ctx, "/Shared/Despidos/caso.md", "secreto")
	g := w.write(t, w.ctx, "/Shared/Despidos/2026/otro.md", "secreto")
	w.mark(t, "/Shared/Despidos")
	moved, err := w.d.MoveFile(w.ctx, drive.Human("ana"), f.ID, "/Shared/caso.md")
	if err != nil || !w.svc.FileMarked(w.ctx, "org", moved) {
		t.Errorf("moving the file took the protection off (%v)", err)
	}
	sub, _ := w.d.FolderByPath(w.ctx, "/Shared/Despidos/2026")
	if _, err := w.d.MoveFolder(w.ctx, drive.Human("ana"), sub.ID, "/Shared/2026"); err != nil {
		t.Fatal(err)
	}
	g, _ = w.d.GetFile(w.ctx, g.ID)
	if !w.svc.FileMarked(w.ctx, "org", g) {
		t.Error("moving the folder took the protection off")
	}
}

func TestStoreErrorCountsAsMarked(t *testing.T) {
	w := newWorld(t)
	f := w.write(t, w.ctx, "/Shared/menu.md", "público")
	w.st.Err = errors.New("down")
	c := application.WithWork(w.ctx, chat("c1"))
	if !w.svc.Local(c, "org") || !w.svc.FileMarked(w.ctx, "org", f) {
		t.Error("an unreadable mark counts as no mark")
	}
	if _, err := w.d.ReadText(c, f, 0, 0, 0); err == nil {
		t.Error("the file was read although the chat could not be marked")
	}
}

func TestOutsideNeverReadsAMarkedFile(t *testing.T) {
	w := newWorld(t)
	f := w.write(t, w.ctx, "/Shared/Despidos/caso.md", "secreto palabra")
	w.mark(t, "/Shared/Despidos")
	out := application.WithOutside(w.ctx)
	if _, err := w.d.ReadText(out, f, 0, 0, 0); !coded(err, CodeOutside) {
		t.Errorf("an outside application read it: %v", err)
	}
	if hits, err := w.d.Retrieve(out, drive.RetrieveQuery{Query: "palabra"}); err != nil || len(hits) != 0 {
		t.Errorf("found from outside: %v %v", hits, err)
	}
	if l, err := w.d.List(out, "/Shared/Despidos"); err != nil || len(l.Files) != 0 {
		t.Errorf("listed from outside: %v %v", l.Files, err)
	}
	// a request asked from outside stays so when it runs later, without the caller's context
	if _, err := w.svc.Follow(out, "org", req("r1")); err != nil {
		t.Fatal(err)
	}
	if _, err := w.d.ReadText(application.WithWork(w.ctx, req("r1")), f, 0, 0, 0); !coded(err, CodeOutside) {
		t.Errorf("a request asked from outside read it: %v", err)
	}
	if _, err := w.d.ReadText(w.ctx, f, 0, 0, 0); err != nil {
		t.Errorf("a person can no longer open it: %v", err)
	}
}

func TestAccountWithoutLocalModelIsTold(t *testing.T) {
	w := newWorld(t)
	f := w.write(t, w.ctx, "/Shared/Despidos/caso.md", "secreto")
	w.mark(t, "/Shared/Despidos")
	w.svc.HasLocalModel = func(context.Context) bool { return false }
	c := application.WithWork(w.ctx, chat("c1"))
	_, err := w.d.ReadText(c, f, 0, 0, 0)
	if !coded(err, CodeNotAllowed) || !contains(err.Error(), "Este documento solo se puede usar con el modelo local y tu cuenta no lo tiene. Pídeselo al administrador.") {
		t.Errorf("err = %v", err)
	}
	if w.svc.Local(c, "org") {
		t.Error("the chat was marked although nothing was read")
	}
}

func TestRecalledPassagesOfMarkedFilesStayOut(t *testing.T) {
	w := newWorld(t)
	f := w.write(t, w.ctx, "/Shared/Despidos/caso.md", "secreto palabra")
	w.write(t, w.ctx, "/Shared/menu.md", "palabra")
	w.mark(t, "/Shared/Despidos")
	c := application.WithWork(w.ctx, chat("c1"))
	if hits, _ := w.d.Retrieve(c, drive.RetrieveQuery{Query: "palabra"}); len(hits) != 1 {
		t.Errorf("a chat nobody asked to open the file got %d passages, want 1", len(hits))
	}
	if w.svc.Local(c, "org") {
		t.Error("recalling marked the chat")
	}
	if _, err := w.d.ReadText(c, f, 0, 0, 0); err != nil {
		t.Fatal(err)
	}
	if hits, _ := w.d.Retrieve(c, drive.RetrieveQuery{Query: "palabra"}); len(hits) != 2 {
		t.Errorf("a marked chat got %d passages, want 2", len(hits))
	}
	if hits, _ := w.d.Retrieve(w.ctx, drive.RetrieveQuery{Query: "palabra"}); len(hits) != 2 {
		t.Errorf("a person searching got %d, want 2", len(hits))
	}
}

func TestAgentSearchAndListMarkTheWork(t *testing.T) {
	w := newWorld(t)
	w.write(t, w.ctx, "/Shared/Despidos/caso.md", "secreto palabra")
	w.mark(t, "/Shared/Despidos")
	fs := &drive.AgentFS{Svc: w.d}
	for i, c := range []struct {
		action string
		args   map[string]any
	}{{"search", map[string]any{"query": "palabra"}}, {"list", map[string]any{"path": "/Shared/Despidos"}}} {
		ctx := application.WithWork(w.ctx, req(string(rune('a'+i))))
		r := fs.Run(ctx, "bot", c.action, c.args, false)
		if !r.OK || !contains(r.Text, "caso.md") {
			t.Fatalf("%s: %+v", c.action, r)
		}
		if !w.svc.Local(ctx, "org") {
			t.Errorf("%s showed a protected file and the work may leave the company", c.action)
		}
		w.svc.HasLocalModel = func(context.Context) bool { return false }
		if r := fs.Run(application.WithWork(w.ctx, req("x"+c.action)), "bot", c.action, c.args, false); contains(r.Text, "caso.md") {
			t.Errorf("%s named a protected file to an account without a local model", c.action)
		}
		w.svc.HasLocalModel = nil
	}
}

func contains(s, sub string) bool { return strings.Contains(s, sub) }

func coded(err error, code string) bool {
	var e *drive.Error
	return errors.As(err, &e) && e.Code == code
}
