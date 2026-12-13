package officedoc

import (
	"archive/zip"
	"bytes"
	"encoding/base64"
	"encoding/xml"
	"image"
	"image/color"
	"image/png"
	"io"
	"strings"
	"testing"
)

// checkPackage fails when a part is not well-formed XML, a relationship points nowhere, or a slide is not
// in the content types: the things that make PowerPoint ask to repair a file.
func checkPackage(t *testing.T, data []byte) *pkg {
	t.Helper()
	p, perr := readPkg(data)
	if perr != nil {
		t.Fatalf("readPkg: %v", perr)
	}
	for name, b := range p.parts {
		if strings.HasSuffix(name, ".xml") || strings.HasSuffix(name, ".rels") {
			d := xml.NewDecoder(bytes.NewReader(b))
			for {
				_, err := d.Token()
				if err == io.EOF {
					break
				}
				if err != nil {
					t.Fatalf("%s is not well-formed: %v", name, err)
				}
			}
		}
		if strings.HasSuffix(name, ".rels") {
			owner := ownerOfRels(name)
			for _, r := range p.rels(owner) {
				if r.mode == "External" {
					continue
				}
				if tgt := resolvePart(owner, r.target); !p.has(tgt) {
					t.Fatalf("%s: relationship %s points at missing %s", name, r.id, tgt)
				}
			}
		}
	}
	ct := string(p.parts["[Content_Types].xml"])
	for name := range p.parts {
		if strings.HasPrefix(name, "ppt/slides/slide") && strings.HasSuffix(name, ".xml") && !strings.Contains(ct, "/"+name+`"`) {
			t.Fatalf("%s is not in the content types", name)
		}
	}
	return p
}

func tinyPNG() string {
	img := image.NewRGBA(image.Rect(0, 0, 8, 4))
	img.Set(1, 1, color.RGBA{10, 102, 194, 255})
	var b bytes.Buffer
	_ = png.Encode(&b, img)
	return base64.StdEncoding.EncodeToString(b.Bytes())
}

func sampleDeck(t *testing.T) Deck {
	t.Helper()
	d, err := ParseDeck(map[string]any{"title": "Plan", "slides": []any{
		map[string]any{"title": "Plan 2027", "subtitle": "Finanzas"},
		map[string]any{"title": "Prioridades", "bullets": []any{"Reducir costos", "  Proveedores nacionales", "Nuevo presupuesto"}, "notes": "Decir gracias"},
		map[string]any{"title": "Cifras", "table": map[string]any{"columns": []any{"Area", "Monto"}, "rows": []any{[]any{"A", 10.0}, []any{"B", 20.0}}}},
		map[string]any{"title": "Ventas", "chart": map[string]any{"type": "column", "title": "Ventas", "categories": []any{"Q1", "Q2"}, "series": []any{map[string]any{"name": "2026", "values": []any{1.0, 2.0}}}},
			"bullets": []any{"Crece"}},
		map[string]any{"title": "Logo", "image": map[string]any{"data_base64": tinyPNG(), "alt": "logo"}},
		map[string]any{"layout": "blank"},
	}})
	if err != nil {
		t.Fatal(err)
	}
	return d
}

func TestBuildPPTXDefaultTemplate(t *testing.T) {
	b, err := BuildPPTX(sampleDeck(t), nil)
	if err != nil {
		t.Fatal(err)
	}
	p := checkPackage(t, b)
	for _, want := range []string{"ppt/slides/slide1.xml", "ppt/slides/slide6.xml", "ppt/charts/chart1.xml", "ppt/embeddings/Microsoft_Excel_Sheet1.xlsx", "ppt/notesSlides/notesSlide1.xml", "ppt/notesMasters/notesMaster1.xml", "ppt/media/image1.png"} {
		if !p.has(want) {
			t.Fatalf("missing part %s", want)
		}
	}
	sl, err := ExtractPPTX(b)
	if err != nil || len(sl) != 6 {
		t.Fatalf("extract: %v %d", err, len(sl))
	}
	if sl[0].Title != "Plan 2027" || sl[1].Notes != "Decir gracias" || sl[2].Lines[0] != "Area | Monto" {
		t.Fatalf("slides = %+v", sl)
	}
	if sl[1].Lines[1] != "Proveedores nacionales" {
		t.Fatalf("lines = %v", sl[1].Lines)
	}
}

// a company template: its own layout names, its theme and a slide that must be dropped
func companyTemplate(t *testing.T) []byte {
	t.Helper()
	p := defaultPkg("Corp")
	th := strings.Replace(string(p.parts["ppt/theme/theme1.xml"]), "0A66C2", "AA1122", 1)
	p.parts["ppt/theme/theme1.xml"] = []byte(th)
	l := strings.Replace(string(p.parts["ppt/slideLayouts/slideLayout2.xml"]), "Titulo y contenido", "Corporativo contenido", 1)
	p.parts["ppt/slideLayouts/slideLayout2.xml"] = []byte(l)
	pr, _ := openPres(p)
	if err := pr.addSlide(Slide{Title: "Slide de la plantilla"}, 0, true); err != nil {
		t.Fatal(err)
	}
	b, err := p.bytes()
	if err != nil {
		t.Fatal(err)
	}
	// make it a .potx
	ct := strings.Replace(string(p.parts["[Content_Types].xml"]), ctPres, "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml", 1)
	p.parts["[Content_Types].xml"] = []byte(ct)
	b, _ = p.bytes()
	return b
}

func TestBuildPPTXWithCompanyTemplate(t *testing.T) {
	tpl := companyTemplate(t)
	names, err := TemplateLayouts(tpl)
	if err != nil || len(names) != 5 || names[1] != "Corporativo contenido" {
		t.Fatalf("layouts = %v %v", names, err)
	}
	d := sampleDeck(t)
	d.Slides[1].Layout = "Corporativo contenido"
	b, err := BuildPPTX(d, tpl)
	if err != nil {
		t.Fatal(err)
	}
	p := checkPackage(t, b)
	if !strings.Contains(string(p.parts["ppt/theme/theme1.xml"]), "AA1122") {
		t.Fatal("the company theme was not kept")
	}
	if strings.Contains(string(p.parts["[Content_Types].xml"]), "template.main") {
		t.Fatal("the result is still a template")
	}
	sl, _ := ExtractPPTX(b)
	if len(sl) != 6 || strings.Contains(sl[0].Title, "plantilla") {
		t.Fatalf("the template's own slide must be gone: %+v", sl)
	}
	// slide 2 uses the named layout
	r, _ := p.relOfType(pptxSlides(p)[1], "slideLayout")
	if !strings.HasSuffix(r.target, "slideLayout2.xml") {
		t.Fatalf("layout = %s", r.target)
	}
}

func pptxSlides(p *pkg) []string {
	pr, _ := openPres(p)
	var out []string
	for _, s := range pr.slides() {
		out = append(out, s.part)
	}
	return out
}

func TestEditPPTXKeepsTheRest(t *testing.T) {
	orig, _ := BuildPPTX(sampleDeck(t), nil)
	ops := []Op{
		{"op": "replace", "old": "Reducir costos", "new": "Reducir gastos"},
		{"op": "set_notes", "index": 2.0, "text": "Nueva nota"},
		{"op": "add_slide", "slide": map[string]any{"title": "Anexo", "bullets": []any{"uno"}, "notes": "n"}, "at": 2.0},
		{"op": "remove_slide", "index": 4.0}, // the table slide (now 4th after the insert)
		{"op": "set_title", "index": 1.0, "text": "Plan 2028"},
		{"op": "move_slide", "from": 1.0, "to": 3.0},
	}
	out, e := Edit("d.pptx", orig, ops)
	if e != nil {
		t.Fatal(e)
	}
	checkPackage(t, out)
	sl, _ := ExtractPPTX(out)
	if len(sl) != 6 {
		t.Fatalf("slides = %d: %+v", len(sl), sl)
	}
	var titles []string
	for _, s := range sl {
		titles = append(titles, s.Title)
	}
	if strings.Join(titles, ",") != "Anexo,Prioridades,Plan 2028,Ventas,Logo," {
		t.Fatalf("titles = %v", titles)
	}
	if sl[1].Lines[0] != "Reducir gastos" || sl[1].Notes != "Nueva nota" {
		t.Fatalf("slide 2 = %+v", sl[1])
	}
	// the original is untouched (the input slice is never modified)
	osl, _ := ExtractPPTX(orig)
	if osl[1].Lines[0] != "Reducir costos" {
		t.Fatal("the original changed")
	}
	// the chart of the removed slide is gone, the one that stays is not
	p, _ := readPkg(out)
	if !p.has("ppt/charts/chart1.xml") {
		t.Fatal("the chart of a kept slide disappeared")
	}
}

func TestEditPPTXRemoveSlideDropsItsParts(t *testing.T) {
	orig, _ := BuildPPTX(sampleDeck(t), nil)
	out, e := Edit("d.pptx", orig, []Op{{"op": "remove_slide", "index": 4.0}})
	if e != nil {
		t.Fatal(e)
	}
	p := checkPackage(t, out)
	if p.has("ppt/charts/chart1.xml") || p.has("ppt/embeddings/Microsoft_Excel_Sheet1.xlsx") {
		t.Fatal("chart parts of a removed slide stay in the file")
	}
}

func TestEditPPTXErrors(t *testing.T) {
	orig, _ := BuildPPTX(sampleDeck(t), nil)
	for name, ops := range map[string][]Op{
		"missing text":  {{"op": "replace", "old": "no existe", "new": "x"}},
		"bad index":     {{"op": "set_notes", "index": 99.0, "text": "x"}},
		"ambiguous":     {{"op": "replace", "old": "e", "new": "x"}},
		"unknown op":    {{"op": "explode"}},
		"no title ph":   {{"op": "set_title", "index": 6.0, "text": "x"}},
		"remove all":    {{"op": "remove_slide", "index": 1.0}, {"op": "remove_slide", "index": 1.0}, {"op": "remove_slide", "index": 1.0}, {"op": "remove_slide", "index": 1.0}, {"op": "remove_slide", "index": 1.0}, {"op": "remove_slide", "index": 1.0}},
		"bad new slide": {{"op": "add_slide", "slide": map[string]any{"chart": map[string]any{"categories": []any{"a"}, "series": []any{map[string]any{"name": "s", "values": []any{1.0, 2.0}}}}}}},
	} {
		if _, e := Edit("d.pptx", orig, ops); e == nil {
			t.Errorf("%s: want an error", name)
		}
	}
}

func TestPPTXRefusesBrokenAndMacroFiles(t *testing.T) {
	if _, e := Edit("x.pptx", []byte("not a zip"), []Op{{"op": "set_notes", "index": 1.0, "text": "x"}}); e == nil {
		t.Fatal("garbage accepted")
	}
	if _, err := TemplateLayouts([]byte("PK\x03\x04junk")); err == nil {
		t.Fatal("corrupt template accepted")
	}
	// a pptx with a macro project
	p := defaultPkg("x")
	p.set("ppt/vbaProject.bin", []byte("macro"))
	b, _ := p.bytes()
	if _, err := TemplateLayouts(b); err == nil || !strings.Contains(err.Error(), CodeMacros) {
		t.Fatalf("macro template: %v", err)
	}
	if !HasMacros(b) {
		t.Fatal("HasMacros")
	}
	if _, e := Edit("x.pptx", b, []Op{{"op": "set_notes", "index": 1.0, "text": "x"}}); e == nil {
		t.Fatal("macro deck edited")
	}
	pm := defaultPkg("x")
	pm.parts["[Content_Types].xml"] = []byte(strings.Replace(string(pm.parts["[Content_Types].xml"]), ctPres, "application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml", 1))
	b2, _ := pm.bytes()
	if !HasMacros(b2) {
		t.Fatal("macroEnabled content type not detected")
	}
	// zip with a path escaping the package
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	w, _ := zw.Create("../evil.xml")
	_, _ = w.Write([]byte("x"))
	w, _ = zw.Create("[Content_Types].xml")
	_, _ = w.Write([]byte("<Types/>"))
	_ = zw.Close()
	if _, perr := readPkg(buf.Bytes()); perr == nil {
		t.Fatal("zip slip accepted")
	}
	// a template without layouts
	nl := defaultPkg("x")
	for n := range nl.parts {
		if strings.HasPrefix(n, "ppt/slideLayouts/") {
			nl.del(n)
		}
	}
	b3, _ := nl.bytes()
	if _, err := TemplateLayouts(b3); err == nil {
		t.Fatal("a template without layouts must be refused")
	}
}

func TestPPTXOddLayoutsStillGetContent(t *testing.T) {
	// a template whose only layout has no placeholders at all
	p := defaultPkg("odd")
	for n := range p.parts {
		if strings.HasPrefix(n, "ppt/slideLayouts/slideLayout") && strings.HasSuffix(n, ".xml") && n != "ppt/slideLayouts/slideLayout5.xml" {
			p.del(n)
			p.del(relsName(n))
			p.dropOverride(n)
		}
	}
	b, _ := p.bytes()
	out, err := BuildPPTX(sampleDeck(t), b)
	if err != nil {
		t.Fatal(err)
	}
	sl, _ := ExtractPPTX(out)
	if len(sl) != 6 || sl[0].Title != "Plan 2027" {
		t.Fatalf("title must survive as a text box: %+v", sl)
	}
}

func TestPPTXHugeInputsAreBounded(t *testing.T) {
	d := Deck{Slides: make([]Slide, MaxSlides+1)}
	if err := d.Normalize(); err == nil {
		t.Fatal("too many slides accepted")
	}
	bul := make([]string, MaxSlideBullets+1)
	d = Deck{Slides: []Slide{{Bullets: bul}}}
	if err := d.Normalize(); err == nil {
		t.Fatal("too many bullets accepted")
	}
	// a decompression bomb: one part larger than the limit
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	w, _ := zw.Create("[Content_Types].xml")
	_, _ = w.Write(bytes.Repeat([]byte("a"), maxPkgPart+10))
	_ = zw.Close()
	if _, perr := readPkg(buf.Bytes()); perr == nil || perr.code != CodeTooLarge {
		t.Fatalf("bomb: %v", perr)
	}
	// a fake image
	_, err := ParseDeck(map[string]any{"slides": []any{map[string]any{"title": "x", "image": map[string]any{"data_base64": base64.StdEncoding.EncodeToString([]byte("nope"))}}}})
	if err != nil {
		t.Fatal(err)
	}
	d2, _ := ParseDeck(map[string]any{"slides": []any{map[string]any{"title": "x", "image": map[string]any{"data_base64": base64.StdEncoding.EncodeToString([]byte("nope"))}}}})
	if _, err := BuildPPTX(d2, nil); err == nil {
		t.Fatal("a fake png was embedded")
	}
}
