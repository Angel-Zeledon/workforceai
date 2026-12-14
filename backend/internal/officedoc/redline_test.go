package officedoc

import (
	"bytes"
	"encoding/xml"
	"io"
	"strings"
	"testing"
	"time"
)

var redOpts = EditOptions{Author: "Agente Legal", Now: time.Date(2026, 12, 13, 10, 0, 0, 0, time.UTC), TrackedDefault: true}

func wellFormed(t *testing.T, s string) {
	t.Helper()
	d := xml.NewDecoder(strings.NewReader(s))
	for {
		_, err := d.Token()
		if err == io.EOF {
			return
		}
		if err != nil {
			t.Fatalf("not well-formed: %v\n%s", err, s)
		}
	}
}

func TestTrackedReplaceAndComment(t *testing.T) {
	src := docxFile(t)
	out, e := EditWith("c.docx", src, ops(t,
		map[string]any{"op": "replace", "old": "total final", "new": "saldo final"},
		map[string]any{"op": "comment", "on": "Segundo", "text": "Revisar con Legal"},
		map[string]any{"op": "insert_after", "anchor": "Segundo parrafo.", "text": " Fin."},
		map[string]any{"op": "append_paragraph", "text": "Nueva clausula"},
	), redOpts)
	if e != nil {
		t.Fatal(e)
	}
	x := docxXML(t, out)
	wellFormed(t, x)
	for _, want := range []string{`<w:del `, `w:author="Agente Legal"`, `w:date="2026-12-13T10:00:00Z"`, `<w:delText xml:space="preserve">total final</w:delText>`, `saldo final`, `<w:commentRangeStart`, `<w:commentReference`} {
		if !strings.Contains(x, want) {
			t.Fatalf("missing %q in %s", want, x)
		}
	}
	ch, err := ListChanges(out)
	if err != nil {
		t.Fatal(err)
	}
	kinds := map[string]int{}
	ids := map[int]bool{}
	for _, c := range ch {
		kinds[c.Kind]++
		if c.Kind != "comment" && ids[c.ID] {
			t.Fatalf("duplicate change id %d", c.ID)
		}
		ids[c.ID] = true
	}
	if kinds["deletion"] != 1 || kinds["insertion"] != 3 || kinds["comment"] != 1 {
		t.Fatalf("changes = %+v", ch)
	}
	// the comments part is in the package
	p, _ := readPkg(out)
	if !p.has("word/comments.xml") || !strings.Contains(string(p.parts["[Content_Types].xml"]), "comments+xml") {
		t.Fatal("comments part missing")
	}
	checkPackage2(t, p)
	// accept all: the text reads as the edited text
	acc, n, err := ResolveChanges(out, true, nil)
	if err != nil || n != 4 {
		t.Fatalf("accept: %d %v", n, err)
	}
	ax := docxXML(t, acc)
	wellFormed(t, ax)
	if strings.Contains(ax, "<w:del ") || strings.Contains(ax, "<w:ins ") || !strings.Contains(ax, "saldo final") || strings.Contains(ax, "total final") {
		t.Fatalf("accepted = %s", ax)
	}
	// reject all: the original text is back
	rej, n, err := ResolveChanges(out, false, nil)
	if err != nil || n != 4 {
		t.Fatalf("reject: %d %v", n, err)
	}
	rx := docxXML(t, rej)
	wellFormed(t, rx)
	if !strings.Contains(rx, "total final") || strings.Contains(rx, "saldo final") || strings.Contains(rx, "delText") || strings.Contains(rx, "Nueva clausula") {
		t.Fatalf("rejected = %s", rx)
	}
	// one by one
	var delID int
	for _, c := range ch {
		if c.Kind == "deletion" {
			delID = c.ID
		}
	}
	_, n, _ = ResolveChanges(out, true, []int{delID})
	if n != 1 {
		t.Fatalf("one change: %d", n)
	}
}

func checkPackage2(t *testing.T, p *pkg) {
	t.Helper()
	for name, b := range p.parts {
		if strings.HasSuffix(name, ".xml") || strings.HasSuffix(name, ".rels") {
			wellFormed(t, string(b))
		}
		if strings.HasSuffix(name, ".rels") {
			owner := ownerOfRels(name)
			for _, r := range p.rels(owner) {
				if r.mode != "External" && !p.has(resolvePart(owner, r.target)) {
					t.Fatalf("%s: dangling %s", name, r.target)
				}
			}
		}
	}
}

func TestTrackedDefaultCanBeTurnedOff(t *testing.T) {
	out, e := EditWith("c.docx", docxFile(t), ops(t, map[string]any{"op": "replace", "old": "Segundo", "new": "Tercer", "tracked": false}), redOpts)
	if e != nil {
		t.Fatal(e)
	}
	if x := docxXML(t, out); strings.Contains(x, "<w:del ") || !strings.Contains(x, "Tercer") {
		t.Fatalf("untracked edit = %s", x)
	}
}

func TestRedlineOnDocumentWithTrackedChanges(t *testing.T) {
	// someone else already inserted "nuevo " and deleted "viejo "
	base := docxFile(t)
	p, _ := readPkg(base)
	x := string(p.parts[docxMainPart])
	x = strings.Replace(x, `<w:p><w:r><w:t xml:space="preserve">Segundo parrafo.</w:t></w:r></w:p>`,
		`<w:p><w:r><w:t xml:space="preserve">Segundo </w:t></w:r><w:del w:id="40" w:author="Ana" w:date="2026-01-01T00:00:00Z"><w:r><w:delText xml:space="preserve">viejo </w:delText></w:r></w:del>`+
			`<w:ins w:id="41" w:author="Ana" w:date="2026-01-01T00:00:00Z"><w:r><w:t xml:space="preserve">nuevo </w:t></w:r><w:r><w:t xml:space="preserve">texto </w:t></w:r></w:ins><w:r><w:t>parrafo.</w:t></w:r></w:p>`, 1)
	if !strings.Contains(x, `w:id="41"`) {
		t.Fatal("fixture not applied")
	}
	p.parts[docxMainPart] = []byte(x)
	src, _ := p.bytes()
	// text deleted by Ana is not visible, so it is not found
	if _, e := EditWith("c.docx", src, ops(t, map[string]any{"op": "replace", "old": "viejo", "new": "x"}), redOpts); e == nil || e.Code != CodeNotFound {
		t.Fatalf("deleted text matched: %v", e)
	}
	// text Ana inserted can be edited: the deletion nests inside her insertion
	out, e := EditWith("c.docx", src, ops(t, map[string]any{"op": "replace", "old": "nuevo", "new": "otro"}), redOpts)
	if e != nil {
		t.Fatal(e)
	}
	ox := docxXML(t, out)
	wellFormed(t, ox)
	ch, _ := ListChanges(out)
	ids := map[int]int{}
	for _, c := range ch {
		ids[c.ID]++
	}
	for id, n := range ids {
		if n > 1 {
			t.Fatalf("id %d used %d times: %+v", id, n, ch)
		}
	}
	if !strings.Contains(ox, `w:author="Ana"`) || !strings.Contains(ox, `w:author="Agente Legal"`) {
		t.Fatalf("authors lost: %s", ox)
	}
	// rejecting only the agent's changes would need ids; accepting everything leaves the final text
	acc, _, err := ResolveChanges(out, true, nil)
	if err != nil {
		t.Fatal(err)
	}
	ax := docxXML(t, acc)
	wellFormed(t, ax)
	if !strings.Contains(strings.Join(strings.Fields(plainText(ax)), " "), "Segundo otro texto parrafo.") {
		t.Fatalf("accepted text = %q", plainText(ax))
	}
	// rejecting all returns to the base the person had before anyone edited (viejo back, nuevo/otro gone)
	rej, _, _ := ResolveChanges(out, false, nil)
	if txt := strings.Join(strings.Fields(plainText(docxXML(t, rej))), " "); !strings.Contains(txt, "Segundo viejo parrafo.") {
		t.Fatalf("rejected text = %q", txt)
	}
}

func plainText(x string) string {
	var b strings.Builder
	for _, m := range reWT.FindAllStringSubmatch(x, -1) {
		b.WriteString(m[1])
	}
	return b.String()
}

func TestRedlineRefusals(t *testing.T) {
	src := docxFile(t)
	if _, e := EditWith("c.docx", src, ops(t, map[string]any{"op": "replace", "old": "nada", "new": "x"}), redOpts); e == nil {
		t.Fatal("missing text accepted")
	}
	if _, e := EditWith("c.docx", src, ops(t, map[string]any{"op": "comment", "on": "total", "text": "x"}), redOpts); e == nil || e.Code != CodeAmbiguous {
		t.Fatalf("ambiguous comment: %v", e)
	}
	// macros are refused even in a file called .docx
	p, _ := readPkg(src)
	p.set("word/vbaProject.bin", []byte("x"))
	mac, _ := p.bytes()
	if _, e := EditWith("c.docx", mac, ops(t, map[string]any{"op": "replace", "old": "Segundo", "new": "x"}), redOpts); e == nil || e.Code != CodeMacros {
		t.Fatalf("macro docx: %v", e)
	}
	if _, _, err := ResolveChanges([]byte("garbage"), true, nil); err == nil {
		t.Fatal("garbage resolved")
	}
	// the input is never modified
	before := append([]byte(nil), src...)
	_, _ = EditWith("c.docx", src, ops(t, map[string]any{"op": "replace", "old": "Segundo", "new": "x"}), redOpts)
	if !bytes.Equal(before, src) {
		t.Fatal("input modified")
	}
}

func TestRedlineWithTextSplitAcrossRunsAndFormatting(t *testing.T) {
	base := docxFile(t)
	p, _ := readPkg(base)
	x := strings.Replace(string(p.parts[docxMainPart]), `<w:r><w:t xml:space="preserve">Segundo parrafo.</w:t></w:r>`,
		`<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">Segun</w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t xml:space="preserve">do parrafo.</w:t></w:r>`, 1)
	p.parts[docxMainPart] = []byte(x)
	src, _ := p.bytes()
	out, e := EditWith("c.docx", src, ops(t, map[string]any{"op": "replace", "old": "do par", "new": "DO PAR"}), redOpts)
	if e != nil {
		t.Fatal(e)
	}
	ox := docxXML(t, out)
	wellFormed(t, ox)
	if !strings.Contains(ox, `<w:rPr><w:i/></w:rPr><w:delText`) || !strings.Contains(ox, "DO PAR") {
		t.Fatalf("formatting lost: %s", ox)
	}
}
