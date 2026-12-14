package officedoc

import (
	"bytes"
	"fmt"
	"image"
	_ "image/jpeg" // registers the decoders DecodeConfig needs
	_ "image/png"
	"path"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/xuri/excelize/v2"
)

// BuildPPTX writes a deck. With a template (the bytes of the company's .potx or .pptx) the master, layouts and theme
// of the template are reused and its own slides are dropped; without one the default blue master is used.
func BuildPPTX(d Deck, template []byte) ([]byte, error) {
	var p *pkg
	if len(template) > 0 {
		var perr *pkgErr
		if p, perr = readPkg(template); perr != nil {
			return nil, &Error{Code: perr.code, Msg: "template: " + perr.msg}
		}
	} else {
		p = defaultPkg(d.Title)
	}
	pr, err := openPres(p)
	if err != nil {
		return nil, err
	}
	pr.asPresentation()
	for len(pr.slides()) > 0 {
		pr.removeSlide(0)
	}
	for i, s := range d.Slides {
		if err := pr.addSlide(s, 0, i == 0); err != nil {
			return nil, err
		}
	}
	return pr.save()
}

// TemplateLayouts lists the layout names of a template (for the page where a leader uploads it).
// It refuses what BuildPPTX would refuse: macros, not a presentation, no layouts.
func TemplateLayouts(data []byte) ([]string, error) {
	p, perr := readPkg(data)
	if perr != nil {
		return nil, &Error{Code: perr.code, Msg: perr.msg}
	}
	pr, err := openPres(p)
	if err != nil {
		return nil, err
	}
	var out []string
	for _, l := range pr.layouts {
		out = append(out, l.name)
	}
	return out, nil
}

// ---- presentation ----

type rect struct{ x, y, cx, cy int }

type phInfo struct {
	typ, idx string
	r        *rect
}

type layoutInfo struct {
	part, master string
	name, typ    string
	title, sub   *phInfo
	body         *phInfo
	nPH          int
}

type slideRef struct {
	id   int
	rid  string
	part string
}

type pres struct {
	p        *pkg
	part     string
	cx, cy   int
	layouts  []layoutInfo
	masters  map[string]rect // master part -> body rect
	nextShp  int
	notesMst string
}

var (
	reSldSz   = regexp.MustCompile(`<p:sldSz\s[^>]*?cx="(\d+)"[^>]*?cy="(\d+)"`)
	reSldList = regexp.MustCompile(`(?s)<p:sldIdLst\s*/>|<p:sldIdLst>.*?</p:sldIdLst>`)
	reSldID   = regexp.MustCompile(`<p:sldId\s[^>]*?/>`)
	reIDAttr  = regexp.MustCompile(`\sid="(\d+)"`)
	reRIDAttr = regexp.MustCompile(`\sr:id="([^"]+)"`)
	reSpBlock = regexp.MustCompile(`(?s)<p:sp>.*?</p:sp>`)
	rePH      = regexp.MustCompile(`<p:ph(\s[^>]*)?/?>`)
	reXfrm    = regexp.MustCompile(`<a:off x="(-?\d+)" y="(-?\d+)"\s*/>\s*<a:ext cx="(\d+)" cy="(\d+)"\s*/>`)
	reLayType = regexp.MustCompile(`<p:sldLayout\s[^>]*?\stype="([^"]*)"`)
	reCSName  = regexp.MustCompile(`<p:cSld(?:\s[^>]*?)?\sname="([^"]*)"`)
	reAttrVal = func(a string) *regexp.Regexp { return regexp.MustCompile(`\s` + a + `="([^"]*)"`) }
)

func openPres(p *pkg) (*pres, error) {
	pr := &pres{p: p, masters: map[string]rect{}, nextShp: 2}
	// the package relationships live in _rels/.rels
	for _, r := range relsAt(p, "_rels/.rels") {
		if strings.HasSuffix(r.typ, "/officeDocument") {
			pr.part = resolvePart("x.xml", r.target)
		}
	}
	if pr.part == "" || !p.has(pr.part) {
		return nil, &Error{Code: CodeUnsupported, Msg: "this is not a PowerPoint file (no presentation part)"}
	}
	px := string(p.parts[pr.part])
	if !strings.Contains(px, "<p:presentation") {
		return nil, &Error{Code: CodeUnsupported, Msg: "this is not a PowerPoint file (the presentation uses an unsupported form)"}
	}
	pr.cx, pr.cy = defaultSldCX, defaultSldCY
	if m := reSldSz.FindStringSubmatch(px); m != nil {
		pr.cx, _ = strconv.Atoi(m[1])
		pr.cy, _ = strconv.Atoi(m[2])
		if pr.cx < 914400 || pr.cy < 914400 || pr.cx > 60000000 || pr.cy > 60000000 {
			pr.cx, pr.cy = defaultSldCX, defaultSldCY
		}
	}
	var names []string
	for n := range p.parts {
		if strings.HasPrefix(n, "ppt/slideLayouts/slideLayout") && strings.HasSuffix(n, ".xml") {
			names = append(names, n)
		}
	}
	sort.Slice(names, func(i, j int) bool { return naturalLess(names[i], names[j]) })
	for _, n := range names {
		pr.layouts = append(pr.layouts, parseLayout(p, n))
	}
	if len(pr.layouts) == 0 {
		return nil, &Error{Code: "template_no_layouts", Msg: "the template has no slide layouts"}
	}
	for _, l := range pr.layouts {
		if _, done := pr.masters[l.master]; done || l.master == "" {
			continue
		}
		pr.masters[l.master] = masterBody(p, l.master, pr.cx, pr.cy)
	}
	return pr, nil
}

func relsAt(p *pkg, name string) []rel {
	b, ok := p.parts[name]
	if !ok {
		return nil
	}
	var out []rel
	for _, m := range reRel.FindAllString(string(b), -1) {
		out = append(out, rel{id: attr(reAttrID, m), typ: attr(reAttrTyp, m), target: attr(reAttrTgt, m), mode: attr(reAttrMod, m)})
	}
	return out
}

func naturalLess(a, b string) bool {
	na, nb := trailingNum(a), trailingNum(b)
	if na != nb {
		return na < nb
	}
	return a < b
}

func trailingNum(s string) int {
	s = strings.TrimSuffix(s, path.Ext(s))
	i := len(s)
	for i > 0 && s[i-1] >= '0' && s[i-1] <= '9' {
		i--
	}
	n, _ := strconv.Atoi(s[i:])
	return n
}

func parsePH(sp string) *phInfo {
	m := rePH.FindStringSubmatch(sp)
	if m == nil {
		return nil
	}
	ph := &phInfo{typ: attr(reAttrVal("type"), m[1]), idx: attr(reAttrVal("idx"), m[1])}
	if x := reXfrm.FindStringSubmatch(sp); x != nil {
		r := rect{}
		r.x, _ = strconv.Atoi(x[1])
		r.y, _ = strconv.Atoi(x[2])
		r.cx, _ = strconv.Atoi(x[3])
		r.cy, _ = strconv.Atoi(x[4])
		if r.cx > 0 && r.cy > 0 {
			ph.r = &r
		}
	}
	return ph
}

func parseLayout(p *pkg, part string) layoutInfo {
	x := string(p.parts[part])
	l := layoutInfo{part: part}
	if m := reLayType.FindStringSubmatch(x); m != nil {
		l.typ = m[1]
	}
	if m := reCSName.FindStringSubmatch(x); m != nil {
		l.name = unesc(m[1])
	}
	if l.name == "" {
		l.name = strings.TrimSuffix(path.Base(part), ".xml")
	}
	if r, ok := p.relOfType(part, "slideMaster"); ok {
		l.master = resolvePart(part, r.target)
	}
	for _, sp := range reSpBlock.FindAllString(x, -1) {
		ph := parsePH(sp)
		if ph == nil {
			continue
		}
		l.nPH++
		switch ph.typ {
		case "title", "ctrTitle":
			if l.title == nil {
				l.title = ph
			}
		case "subTitle":
			if l.sub == nil {
				l.sub = ph
			}
		case "", "body", "obj":
			if l.body == nil {
				l.body = ph
			}
		}
	}
	return l
}

func masterBody(p *pkg, part string, cx, cy int) rect {
	x := string(p.parts[part])
	for _, sp := range reSpBlock.FindAllString(x, -1) {
		if ph := parsePH(sp); ph != nil && ph.typ == "body" && ph.r != nil {
			return *ph.r
		}
	}
	return rect{cx / 20, cy * 25 / 100, cx * 90 / 100, cy * 65 / 100}
}

func (pr *pres) asPresentation() {
	ct := string(pr.p.parts["[Content_Types].xml"])
	re := regexp.MustCompile(`(<Override PartName="/` + regexp.QuoteMeta(pr.part) + `"[^>]*ContentType=")[^"]*"`)
	ct = re.ReplaceAllString(ct, `${1}`+ctPres+`"`)
	pr.p.parts["[Content_Types].xml"] = []byte(ct)
}

func (pr *pres) xml() string { return string(pr.p.parts[pr.part]) }

func (pr *pres) slides() []slideRef {
	m := reSldList.FindString(pr.xml())
	var out []slideRef
	rels := map[string]string{}
	for _, r := range pr.p.rels(pr.part) {
		rels[r.id] = resolvePart(pr.part, r.target)
	}
	for _, e := range reSldID.FindAllString(m, -1) {
		id, _ := strconv.Atoi(attrOf(reIDAttr, e))
		rid := attrOf(reRIDAttr, e)
		if part := rels[rid]; part != "" && pr.p.has(part) {
			out = append(out, slideRef{id: id, rid: rid, part: part})
		}
	}
	return out
}

func attrOf(re *regexp.Regexp, s string) string {
	if m := re.FindStringSubmatch(s); m != nil {
		return m[1]
	}
	return ""
}

func (pr *pres) setSlideList(sl []slideRef) {
	var b strings.Builder
	if len(sl) > 0 {
		b.WriteString(`<p:sldIdLst>`)
		for _, s := range sl {
			b.WriteString(`<p:sldId id="` + itoa(s.id) + `" r:id="` + s.rid + `"/>`)
		}
		b.WriteString(`</p:sldIdLst>`)
	}
	x := pr.xml()
	switch {
	case reSldList.MatchString(x):
		x = reSldList.ReplaceAllLiteralString(x, b.String())
	case b.Len() > 0:
		for _, anchor := range []string{"</p:notesMasterIdLst>", "</p:handoutMasterIdLst>", "</p:sldMasterIdLst>"} {
			if i := strings.LastIndex(x, anchor); i >= 0 {
				x = x[:i+len(anchor)] + b.String() + x[i+len(anchor):]
				break
			}
		}
	}
	pr.p.parts[pr.part] = []byte(x)
}

// sections: PowerPoint keeps every slide id inside a section; a slide that is in none triggers a repair.
func (pr *pres) sectionAdd(id int) {
	x := pr.xml()
	i := strings.LastIndex(x, "</p14:sldIdLst>")
	if i < 0 {
		return
	}
	pr.p.parts[pr.part] = []byte(x[:i] + `<p14:sldId id="` + itoa(id) + `"/>` + x[i:])
}

func (pr *pres) sectionDrop(id int) {
	re := regexp.MustCompile(`<p14:sldId\s+id="` + itoa(id) + `"\s*/>`)
	pr.p.parts[pr.part] = []byte(re.ReplaceAllString(pr.xml(), ""))
}

func (pr *pres) newSlideID(sl []slideRef) int {
	max := 255
	for _, s := range sl {
		if s.id > max {
			max = s.id
		}
	}
	for _, m := range regexp.MustCompile(`<p14:sldId\s+id="(\d+)"`).FindAllStringSubmatch(pr.xml(), -1) {
		if n, _ := strconv.Atoi(m[1]); n > max {
			max = n
		}
	}
	return max + 1
}

func (pr *pres) save() ([]byte, error) {
	out, err := pr.p.bytes()
	if err != nil {
		return nil, &Error{Code: "build_failed", Msg: "could not write the presentation"}
	}
	return out, nil
}

// ---- remove ----

func (pr *pres) removeSlide(i int) {
	sl := pr.slides()
	if i < 0 || i >= len(sl) {
		return
	}
	s := sl[i]
	skip := map[string]bool{s.part: true}
	var kill []string
	for _, r := range pr.p.rels(s.part) {
		if r.mode == "External" {
			continue
		}
		t := resolvePart(s.part, r.target)
		switch {
		case strings.HasSuffix(r.typ, "/notesSlide"):
			skip[t] = true
			kill = append(kill, t)
		case strings.HasSuffix(r.typ, "/chart"), strings.HasSuffix(r.typ, "/image"):
			kill = append(kill, t)
		}
	}
	for _, t := range kill {
		if strings.HasSuffix(t, ".xml") && strings.Contains(t, "/charts/") {
			skip[t] = true
		}
	}
	for _, t := range kill {
		if pr.p.referrers(t, skip) > 0 {
			continue
		}
		if strings.Contains(t, "/charts/") { // its embedded workbook goes with it
			for _, r := range pr.p.rels(t) {
				e := resolvePart(t, r.target)
				if r.mode != "External" && pr.p.referrers(e, skip) == 0 {
					pr.p.del(e)
				}
			}
		}
		pr.p.del(t)
		pr.p.del(relsName(t))
		pr.p.dropOverride(t)
	}
	pr.p.del(s.part)
	pr.p.del(relsName(s.part))
	pr.p.dropOverride(s.part)
	rs := pr.p.rels(pr.part)
	keep := rs[:0]
	for _, r := range rs {
		if r.id != s.rid {
			keep = append(keep, r)
		}
	}
	pr.p.writeRels(pr.part, keep)
	pr.sectionDrop(s.id)
	pr.setSlideList(append(append([]slideRef(nil), sl[:i]...), sl[i+1:]...))
}

// ---- add ----

func (pr *pres) pickLayout(s Slide, first bool) layoutInfo {
	want := strings.ToLower(strings.TrimSpace(s.Layout))
	if want != "" {
		for _, l := range pr.layouts { // the exact name in the company template
			if strings.EqualFold(l.name, s.Layout) {
				return l
			}
		}
	}
	kind := want
	switch kind {
	case "title", "portada", "cover":
		kind = "title"
	case "content", "contenido", "obj", "bullets":
		kind = "content"
	case "section", "seccion", "sección", "secHead":
		kind = "section"
	case "title_only", "solo titulo", "title only", "titleonly":
		kind = "titleOnly"
	case "blank", "blanco", "en blanco":
		kind = "blank"
	default:
		hasVisual := s.Table != nil || s.Chart != nil || s.Image != nil
		switch {
		case len(s.Bullets) > 0 || s.Text != "":
			kind = "content"
		case first && s.Subtitle != "":
			kind = "title"
		case hasVisual:
			kind = "titleOnly"
		case first:
			kind = "title"
		case s.Title != "":
			kind = "section"
		default:
			kind = "blank"
		}
	}
	find := func(f func(layoutInfo) bool) (layoutInfo, bool) {
		for _, l := range pr.layouts {
			if f(l) {
				return l, true
			}
		}
		return layoutInfo{}, false
	}
	var l layoutInfo
	var ok bool
	switch kind {
	case "title":
		l, ok = find(func(l layoutInfo) bool { return l.typ == "title" })
		if !ok {
			l, ok = find(func(l layoutInfo) bool { return l.title != nil && l.sub != nil })
		}
	case "content":
		l, ok = find(func(l layoutInfo) bool { return l.typ == "obj" && l.title != nil && l.body != nil })
		if !ok {
			l, ok = find(func(l layoutInfo) bool { return l.title != nil && l.body != nil && l.typ != "title" })
		}
	case "section":
		l, ok = find(func(l layoutInfo) bool { return l.typ == "secHead" })
		if !ok {
			l, ok = find(func(l layoutInfo) bool { return l.typ == "titleOnly" })
		}
	case "titleOnly":
		l, ok = find(func(l layoutInfo) bool { return l.typ == "titleOnly" })
		if !ok {
			l, ok = find(func(l layoutInfo) bool { return l.title != nil && l.body == nil && l.typ != "title" })
		}
	case "blank":
		l, ok = find(func(l layoutInfo) bool { return l.typ == "blank" || l.nPH == 0 })
	}
	if ok {
		return l
	}
	if s.Title != "" || len(s.Bullets) > 0 { // odd template: any layout that has a title, else the first one
		if l, ok := find(func(l layoutInfo) bool { return l.title != nil }); ok {
			return l
		}
	}
	return pr.layouts[0]
}

type shapeBuilder struct {
	id  int
	buf strings.Builder
}

func (b *shapeBuilder) next() int { b.id++; return b.id }

func xfrmXML(r rect) string {
	return `<a:xfrm><a:off x="` + itoa(r.x) + `" y="` + itoa(r.y) + `"/><a:ext cx="` + itoa(r.cx) + `" cy="` + itoa(r.cy) + `"/></a:xfrm>`
}

func phAttr(ph *phInfo) string {
	var a []string
	if ph.typ != "" {
		a = append(a, `type="`+esc(ph.typ)+`"`)
	}
	if ph.idx != "" {
		a = append(a, `idx="`+esc(ph.idx)+`"`)
	}
	return strings.Join(a, " ")
}

func apara(text string, extra string) string { // an a:p with one run
	return `<a:p>` + extra + `<a:r><a:rPr lang="es-ES" dirty="0"/><a:t>` + esc(text) + `</a:t></a:r></a:p>`
}

func (b *shapeBuilder) placeholder(name string, ph *phInfo, r *rect, paras string) {
	id := b.next()
	sp := ""
	if r != nil {
		sp = xfrmXML(*r)
	}
	b.buf.WriteString(`<p:sp><p:nvSpPr><p:cNvPr id="` + itoa(id) + `" name="` + name + ` ` + itoa(id) + `"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph ` + phAttr(ph) + `/></p:nvPr></p:nvSpPr>` +
		`<p:spPr>` + sp + `</p:spPr><p:txBody><a:bodyPr><a:normAutofit/></a:bodyPr><a:lstStyle/>` + paras + `</p:txBody></p:sp>`)
}

// textBox is the fallback when the layout has no placeholder for the content.
func (b *shapeBuilder) textBox(name string, r rect, paras string) {
	id := b.next()
	b.buf.WriteString(`<p:sp><p:nvSpPr><p:cNvPr id="` + itoa(id) + `" name="` + name + ` ` + itoa(id) + `"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>` +
		`<p:spPr>` + xfrmXML(r) + `<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr><p:txBody><a:bodyPr wrap="square"><a:normAutofit/></a:bodyPr><a:lstStyle/>` + paras + `</p:txBody></p:sp>`)
}

func bulletParas(items []string, inPlaceholder bool) string {
	var b strings.Builder
	for _, it := range items {
		lv := 0
		for strings.HasPrefix(it, "\t") && lv < 3 {
			lv++
			it = it[1:]
		}
		pp := ""
		if inPlaceholder {
			pp = `<a:pPr lvl="` + itoa(lv) + `"/>`
		} else {
			pp = `<a:pPr marL="` + itoa(285750+lv*400000) + `" indent="-285750"><a:buFont typeface="Arial"/><a:buChar char="&#8226;"/></a:pPr>`
		}
		b.WriteString(apara(it, pp))
	}
	return b.String()
}

func textParas(text string, inPlaceholder bool) string {
	var b strings.Builder
	for _, ln := range strings.Split(text, "\n") {
		if strings.TrimSpace(ln) == "" {
			continue
		}
		pp := `<a:pPr marL="0" indent="0"><a:buNone/></a:pPr>`
		b.WriteString(apara(ln, pp))
	}
	return b.String()
}

func (pr *pres) bodyRect(l layoutInfo) rect {
	if l.body != nil && l.body.r != nil {
		return *l.body.r
	}
	if r, ok := pr.masters[l.master]; ok {
		return r
	}
	return rect{pr.cx / 20, pr.cy * 25 / 100, pr.cx * 90 / 100, pr.cy * 65 / 100}
}

func (pr *pres) addSlide(s Slide, at int, first bool) error {
	l := pr.pickLayout(s, first)
	sl := pr.slides()
	part := pr.p.nextName("ppt/slides", "slide", ".xml")
	// the numbering of file names must also avoid names left by removed slides of other parts
	pr.p.set(part, nil)
	b := &shapeBuilder{id: 1}
	content := pr.bodyRect(l)
	hasVisual := s.Table != nil || s.Chart != nil || s.Image != nil
	bodyR, visR := content, content
	if hasVisual && (len(s.Bullets) > 0 || s.Text != "") {
		bodyR = rect{content.x, content.y, content.cx * 46 / 100, content.cy}
		visR = rect{content.x + content.cx*50/100, content.y, content.cx * 50 / 100, content.cy}
	}
	// title
	switch {
	case s.Title != "" && l.title != nil:
		b.placeholder("Title", l.title, nil, apara(s.Title, ""))
	case s.Title != "":
		b.textBox("Title", rect{pr.cx / 20, pr.cy * 4 / 100, pr.cx * 90 / 100, pr.cy * 14 / 100}, `<a:p><a:r><a:rPr lang="es-ES" sz="3200" b="1" dirty="0"><a:solidFill><a:schemeClr val="accent1"/></a:solidFill></a:rPr><a:t>`+esc(s.Title)+`</a:t></a:r></a:p>`)
	}
	if s.Subtitle != "" {
		if l.sub != nil {
			b.placeholder("Subtitle", l.sub, nil, apara(s.Subtitle, ""))
		} else if l.body != nil && len(s.Bullets) == 0 && s.Text == "" {
			b.placeholder("Subtitle", l.body, nil, apara(s.Subtitle, ""))
		} else {
			b.textBox("Subtitle", rect{pr.cx / 20, pr.cy * 20 / 100, pr.cx * 90 / 100, pr.cy * 8 / 100}, apara(s.Subtitle, ""))
		}
	}
	// body text
	if len(s.Bullets) > 0 || s.Text != "" {
		var inPH = l.body != nil
		paras := ""
		if len(s.Bullets) > 0 {
			paras += bulletParas(s.Bullets, inPH)
		}
		if s.Text != "" {
			paras += textParas(s.Text, inPH)
		}
		if inPH {
			var ov *rect
			if hasVisual {
				ov = &bodyR
			}
			b.placeholder("Content", l.body, ov, paras)
		} else {
			b.textBox("Content", bodyR, paras)
		}
	}
	var slideRels []rel
	addRel := func(typ, target string) string {
		id := "rId" + itoa(len(slideRels)+2) // rId1 is the layout
		slideRels = append(slideRels, rel{id: id, typ: typ, target: target})
		return id
	}
	if t := s.Table; t != nil {
		pr.writeTable(b, *t, visR)
	}
	if c := s.Chart; c != nil {
		cp, err := pr.writeChartPart(*c)
		if err != nil {
			return err
		}
		rid := addRel(relNS+"chart", relTarget(part, cp))
		id := b.next()
		b.buf.WriteString(`<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="` + itoa(id) + `" name="Grafico ` + itoa(id) + `"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>` +
			`<p:xfrm><a:off x="` + itoa(visR.x) + `" y="` + itoa(visR.y) + `"/><a:ext cx="` + itoa(visR.cx) + `" cy="` + itoa(visR.cy) + `"/></p:xfrm>` +
			`<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="` + rid + `"/></a:graphicData></a:graphic></p:graphicFrame>`)
	}
	if im := s.Image; im != nil {
		cfg, format, err := image.DecodeConfig(bytes.NewReader(im.Data))
		if err != nil || (format != "png" && format != "jpeg") || cfg.Width <= 0 || cfg.Height <= 0 || cfg.Width > 20000 || cfg.Height > 20000 {
			return bad("the image of a slide must be a valid png or jpeg")
		}
		ext := "png"
		if format == "jpeg" {
			ext = "jpeg"
		}
		mp := pr.p.nextName("ppt/media", "image", "."+ext)
		pr.p.set(mp, im.Data)
		pr.p.addDefault(ext, "image/"+ext)
		rid := addRel(relNS+"image", relTarget(part, mp))
		w, h := visR.cx, visR.cx*cfg.Height/cfg.Width
		if h > visR.cy {
			h = visR.cy
			w = visR.cy * cfg.Width / cfg.Height
		}
		r := rect{visR.x + (visR.cx-w)/2, visR.y, w, h}
		id := b.next()
		b.buf.WriteString(`<p:pic><p:nvPicPr><p:cNvPr id="` + itoa(id) + `" name="Imagen ` + itoa(id) + `" descr="` + esc(im.Alt) + `"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>` +
			`<p:blipFill><a:blip r:embed="` + rid + `"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr>` + xfrmXML(r) + `<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>`)
	}
	slideXML := hdr + `<p:sld ` + nsA + ` ` + nsR + ` ` + nsP + `><p:cSld><p:spTree>` + grpXML + b.buf.String() + `</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>`
	pr.p.set(part, []byte(slideXML))
	pr.p.addOverride(part, ctSlide)
	rels := append([]rel{{id: "rId1", typ: relNS + "slideLayout", target: relTarget(part, l.part)}}, slideRels...)
	pr.p.writeRels(part, rels)
	if s.Notes != "" {
		if err := pr.setNotes(part, s.Notes); err != nil {
			return err
		}
	}
	rid := pr.p.addRel(pr.part, relNS+"slide", part)
	id := pr.newSlideID(sl)
	ref := slideRef{id: id, rid: rid, part: part}
	if at < 1 || at > len(sl) {
		sl = append(sl, ref)
	} else {
		sl = append(sl[:at-1], append([]slideRef{ref}, sl[at-1:]...)...)
	}
	pr.setSlideList(sl)
	pr.sectionAdd(id)
	return nil
}

func (pr *pres) writeTable(b *shapeBuilder, t SlideTable, r rect) {
	cols := len(t.Columns)
	rows := len(t.Rows) + 1
	rowH := 370840
	if rows*rowH > r.cy {
		rowH = max(r.cy/rows, 228600)
	}
	sz := 1400
	if rows > 12 || cols > 6 {
		sz = 1100
	}
	tbl := resolve("", t.Columns, t.Rows)
	tb := &tbl
	var g strings.Builder
	cw := r.cx / cols
	for i := 0; i < cols; i++ {
		g.WriteString(`<a:gridCol w="` + itoa(cw) + `"/>`)
	}
	cell := func(text string, header bool, band bool) string {
		rp := `<a:rPr lang="es-ES" sz="` + itoa(sz) + `" dirty="0"`
		fill := ``
		if header {
			rp += ` b="1"><a:solidFill><a:schemeClr val="bg1"/></a:solidFill></a:rPr>`
			fill = `<a:solidFill><a:schemeClr val="accent1"/></a:solidFill>`
		} else {
			rp += `><a:solidFill><a:schemeClr val="tx1"/></a:solidFill></a:rPr>`
			if band {
				fill = `<a:solidFill><a:schemeClr val="bg2"/></a:solidFill>`
			} else {
				fill = `<a:solidFill><a:schemeClr val="bg1"/></a:solidFill>`
			}
		}
		return `<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r>` + rp + `<a:t>` + esc(text) + `</a:t></a:r></a:p></a:txBody><a:tcPr>` + fill + `</a:tcPr></a:tc>`
	}
	var rs strings.Builder
	rs.WriteString(`<a:tr h="` + itoa(rowH) + `">`)
	for i, c := range t.Columns {
		rs.WriteString(cell(firstNonEmpty(c.Header, colName(i)), true, false))
	}
	rs.WriteString(`</a:tr>`)
	for ri := range t.Rows {
		rs.WriteString(`<a:tr h="` + itoa(rowH) + `">`)
		for ci := 0; ci < cols; ci++ {
			rs.WriteString(cell(tb.display(ci, tb.cellAt(ri, ci)), false, ri%2 == 1))
		}
		rs.WriteString(`</a:tr>`)
	}
	id := b.next()
	b.buf.WriteString(`<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="` + itoa(id) + `" name="Tabla ` + itoa(id) + `"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>` +
		`<p:xfrm><a:off x="` + itoa(r.x) + `" y="` + itoa(r.y) + `"/><a:ext cx="` + itoa(cw*cols) + `" cy="` + itoa(rowH*rows) + `"/></p:xfrm>` +
		`<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>` + g.String() + `</a:tblGrid>` + rs.String() + `</a:tbl></a:graphicData></a:graphic></p:graphicFrame>`)
}

// ---- charts ----

func colLetter(i int) string { return string(rune('A' + i)) }

func (pr *pres) writeChartPart(c SlideChart) (string, error) {
	part := pr.p.nextName("ppt/charts", "chart", ".xml")
	pr.p.set(part, nil)
	n := len(c.Categories)
	series := c.Series
	if c.Type == "pie" {
		series = series[:1]
	}
	// the data lives in an embedded workbook too, so "Edit data" works in PowerPoint
	f := excelize.NewFile()
	defer f.Close()
	_ = f.SetCellValue("Sheet1", "A1", " ")
	for i, cat := range c.Categories {
		_ = f.SetCellValue("Sheet1", fmt.Sprintf("A%d", i+2), cat)
	}
	for si, s := range series {
		_ = f.SetCellValue("Sheet1", fmt.Sprintf("%s1", colLetter(si+1)), s.Name)
		for i, v := range s.Values {
			_ = f.SetCellValue("Sheet1", fmt.Sprintf("%s%d", colLetter(si+1), i+2), v)
		}
	}
	buf, err := f.WriteToBuffer()
	if err != nil {
		return "", &Error{Code: "build_failed", Msg: "could not build the chart data"}
	}
	emb := pr.p.nextName("ppt/embeddings", "Microsoft_Excel_Sheet", ".xlsx")
	pr.p.set(emb, buf.Bytes())
	pr.p.addDefault("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

	catXML := `<c:cat><c:strRef><c:f>Sheet1!$A$2:$A$` + itoa(n+1) + `</c:f><c:strCache><c:ptCount val="` + itoa(n) + `"/>`
	for i, cat := range c.Categories {
		catXML += `<c:pt idx="` + itoa(i) + `"><c:v>` + esc(cat) + `</c:v></c:pt>`
	}
	catXML += `</c:strCache></c:strRef></c:cat>`
	var sers strings.Builder
	for si, s := range series {
		col := colLetter(si + 1)
		clr := `<a:solidFill><a:schemeClr val="accent` + itoa(si%6+1) + `"/></a:solidFill>`
		sers.WriteString(`<c:ser><c:idx val="` + itoa(si) + `"/><c:order val="` + itoa(si) + `"/><c:tx><c:strRef><c:f>Sheet1!$` + col + `$1</c:f><c:strCache><c:ptCount val="1"/><c:pt idx="0"><c:v>` + esc(s.Name) + `</c:v></c:pt></c:strCache></c:strRef></c:tx>`)
		switch c.Type {
		case "line":
			sers.WriteString(`<c:spPr><a:ln w="28575" cap="rnd">` + clr + `<a:round/></a:ln></c:spPr><c:marker><c:symbol val="circle"/><c:size val="6"/></c:marker>`)
		case "pie":
			for i := 0; i < n; i++ {
				sers.WriteString(``)
			}
		default:
			sers.WriteString(`<c:spPr>` + clr + `</c:spPr><c:invertIfNegative val="0"/>`)
		}
		if c.Type == "pie" {
			for i := 0; i < n; i++ {
				sers.WriteString(`<c:dPt><c:idx val="` + itoa(i) + `"/><c:bubble3D val="0"/><c:spPr><a:solidFill><a:schemeClr val="accent` + itoa(i%6+1) + `"/></a:solidFill></c:spPr></c:dPt>`)
			}
		}
		sers.WriteString(catXML + `<c:val><c:numRef><c:f>Sheet1!$` + col + `$2:$` + col + `$` + itoa(n+1) + `</c:f><c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="` + itoa(n) + `"/>`)
		for i, v := range s.Values {
			sers.WriteString(`<c:pt idx="` + itoa(i) + `"><c:v>` + strconv.FormatFloat(v, 'f', -1, 64) + `</c:v></c:pt>`)
		}
		sers.WriteString(`</c:numCache></c:numRef></c:val>`)
		if c.Type == "line" {
			sers.WriteString(`<c:smooth val="0"/>`)
		}
		sers.WriteString(`</c:ser>`)
	}
	axes := `<c:axId val="111111"/><c:axId val="222222"/>`
	axDefs := `<c:catAx><c:axId val="111111"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:delete val="0"/><c:axPos val="` + map[bool]string{true: "l", false: "b"}[c.Type == "barh"] + `"/><c:numFmt formatCode="General" sourceLinked="0"/><c:majorTickMark val="none"/><c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/><c:crossAx val="222222"/><c:crosses val="autoZero"/><c:auto val="1"/><c:lblAlgn val="ctr"/><c:lblOffset val="100"/><c:noMultiLvlLbl val="0"/></c:catAx>` +
		`<c:valAx><c:axId val="222222"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:delete val="0"/><c:axPos val="` + map[bool]string{true: "b", false: "l"}[c.Type == "barh"] + `"/><c:majorGridlines/><c:numFmt formatCode="General" sourceLinked="0"/><c:majorTickMark val="none"/><c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/><c:crossAx val="111111"/><c:crosses val="autoZero"/><c:crossBetween val="between"/></c:valAx>`
	var plot string
	switch c.Type {
	case "line":
		plot = `<c:lineChart><c:grouping val="standard"/><c:varyColors val="0"/>` + sers.String() + `<c:marker val="1"/>` + axes + `</c:lineChart>` + axDefs
	case "pie":
		plot = `<c:pieChart><c:varyColors val="1"/>` + sers.String() + `<c:firstSliceAng val="0"/></c:pieChart>`
	default:
		dir := "col"
		if c.Type == "barh" {
			dir = "bar"
		}
		plot = `<c:barChart><c:barDir val="` + dir + `"/><c:grouping val="clustered"/><c:varyColors val="0"/>` + sers.String() + `<c:gapWidth val="150"/>` + axes + `</c:barChart>` + axDefs
	}
	title, atd := "", "1"
	if c.Title != "" {
		title = `<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="es-ES" sz="1600" b="1"/><a:t>` + esc(c.Title) + `</a:t></a:r></a:p></c:rich></c:tx><c:overlay val="0"/></c:title>`
		atd = "0"
	}
	legend := ""
	if len(series) > 1 || c.Type == "pie" {
		legend = `<c:legend><c:legendPos val="b"/><c:overlay val="0"/></c:legend>`
	}
	x := hdr + `<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" ` + nsA + ` ` + nsR + `><c:roundedCorners val="0"/><c:chart>` + title +
		`<c:autoTitleDeleted val="` + atd + `"/><c:plotArea><c:layout/>` + plot + `</c:plotArea>` + legend + `<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart>` +
		`<c:externalData r:id="rId1"><c:autoUpdate val="0"/></c:externalData></c:chartSpace>`
	pr.p.set(part, []byte(x))
	pr.p.addOverride(part, ctChart)
	pr.p.writeRels(part, []rel{{id: "rId1", typ: relNS + "package", target: relTarget(part, emb)}})
	return part, nil
}

// ---- notes ----

func (pr *pres) ensureNotesMaster() (string, error) {
	if pr.notesMst != "" {
		return pr.notesMst, nil
	}
	if r, ok := pr.p.relOfType(pr.part, "notesMaster"); ok {
		pr.notesMst = resolvePart(pr.part, r.target)
		if pr.p.has(pr.notesMst) {
			return pr.notesMst, nil
		}
	}
	// a theme of its own: a copy of the first one
	var srcTheme string
	for _, r := range pr.p.rels(pr.part) {
		if strings.HasSuffix(r.typ, "/theme") {
			srcTheme = resolvePart(pr.part, r.target)
		}
	}
	if srcTheme == "" || !pr.p.has(srcTheme) {
		return "", bad("the template has no theme")
	}
	th := pr.p.nextName("ppt/theme", "theme", ".xml")
	pr.p.set(th, append([]byte(nil), pr.p.parts[srcTheme]...))
	pr.p.addOverride(th, ctTheme)
	nm := "ppt/notesMasters/notesMaster1.xml"
	for i := 2; pr.p.has(nm); i++ {
		nm = "ppt/notesMasters/notesMaster" + itoa(i) + ".xml"
	}
	img := phShape(2, "Slide Image Placeholder 1", `type="sldImg" idx="2"`, 685800, 1143000, 5486400, 3086100, ``)
	img = strings.Replace(img, `<p:txBody><a:bodyPr/><a:lstStyle/></p:txBody>`, ``, 1)
	body := phShape(3, "Notes Placeholder 2", `type="body" sz="quarter" idx="3"`, 685800, 4400550, 5486400, 3600450, `<a:p><a:pPr lvl="0"/><a:r><a:rPr lang="es-ES"/><a:t>Notas</a:t></a:r></a:p>`)
	pr.p.set(nm, []byte(hdr+`<p:notesMaster `+nsA+` `+nsR+` `+nsP+`><p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg><p:spTree>`+grpXML+img+body+`</p:spTree></p:cSld>`+
		`<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>`+
		`<p:notesStyle><a:lvl1pPr marL="0" algn="l"><a:defRPr sz="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/></a:defRPr></a:lvl1pPr></p:notesStyle></p:notesMaster>`))
	pr.p.addOverride(nm, ctNotesM)
	pr.p.writeRels(nm, []rel{{id: "rId1", typ: relNS + "theme", target: relTarget(nm, th)}})
	rid := pr.p.addRel(pr.part, relNS+"notesMaster", nm)
	x := pr.xml()
	lst := `<p:notesMasterIdLst><p:notesMasterId r:id="` + rid + `"/></p:notesMasterIdLst>`
	if i := strings.Index(x, "</p:sldMasterIdLst>"); i >= 0 && !strings.Contains(x, "<p:notesMasterIdLst") {
		x = x[:i+len("</p:sldMasterIdLst>")] + lst + x[i+len("</p:sldMasterIdLst>"):]
	}
	pr.p.parts[pr.part] = []byte(x)
	pr.notesMst = nm
	return nm, nil
}

// setNotes writes the speaker notes of a slide part (creating the notes page when it has none).
func (pr *pres) setNotes(slidePart, text string) error {
	paras := ""
	for _, ln := range strings.Split(text, "\n") {
		if strings.TrimSpace(ln) != "" {
			paras += apara(ln, "")
		}
	}
	if paras == "" {
		paras = `<a:p><a:endParaRPr lang="es-ES"/></a:p>`
	}
	if r, ok := pr.p.relOfType(slidePart, "notesSlide"); ok {
		np := resolvePart(slidePart, r.target)
		if x, ok := pr.p.parts[np]; ok {
			s := string(x)
			for _, sp := range reSpBlock.FindAllString(s, -1) {
				if ph := parsePH(sp); ph != nil && ph.typ == "body" {
					nsp := regexp.MustCompile(`(?s)<p:txBody>.*</p:txBody>`).ReplaceAllLiteralString(sp, `<p:txBody><a:bodyPr/><a:lstStyle/>`+paras+`</p:txBody>`)
					s = strings.Replace(s, sp, nsp, 1)
					pr.p.parts[np] = []byte(s)
					return nil
				}
			}
			return nil
		}
	}
	nm, err := pr.ensureNotesMaster()
	if err != nil {
		return err
	}
	np := pr.p.nextName("ppt/notesSlides", "notesSlide", ".xml")
	img := `<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>`
	body := `<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>` + paras + `</p:txBody></p:sp>`
	pr.p.set(np, []byte(hdr+`<p:notes `+nsA+` `+nsR+` `+nsP+`><p:cSld><p:spTree>`+grpXML+img+body+`</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>`))
	pr.p.addOverride(np, ctNotes)
	pr.p.writeRels(np, []rel{{id: "rId1", typ: relNS + "notesMaster", target: relTarget(np, nm)}, {id: "rId2", typ: relNS + "slide", target: relTarget(np, slidePart)}})
	pr.p.addRel(slidePart, relNS+"notesSlide", np)
	return nil
}
