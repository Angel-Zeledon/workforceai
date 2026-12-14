package officedoc

import (
	"html"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

// Tracked changes (redline) in .docx. An edit made as a tracked change leaves the original text in the file as
// w:del and the new text as w:ins, both signed with the author (the agent's name) and the date, so a reviewer
// accepts or rejects each one in Word. Comments go in word/comments.xml, anchored on the text they talk about.
//
// Documents that already carry tracked changes are handled: text another author inserted can be edited (the
// deletion is nested inside their w:ins, which is what Word writes), text they deleted is not visible and is
// never matched, and ids stay unique.

// EditOptions control how Edit writes docx changes.
type EditOptions struct {
	// Author signs tracked changes and comments (the agent's name).
	Author string
	// Now is the date written on them (zero: time.Now()).
	Now time.Time
	// TrackedDefault makes every docx text edit a tracked change unless the operation says "tracked": false.
	TrackedDefault bool
}

// redCtx carries the state of one docx edit.
type redCtx struct {
	author   string
	date     string
	nextID   int
	comments []redComment
}

type redComment struct {
	id   int
	text string
}

var reWID = regexp.MustCompile(`\sw:id="(\d+)"`)

func newRedCtx(doc string, o EditOptions) *redCtx {
	c := &redCtx{author: oneLine(o.Author, 80), date: ""}
	if c.author == "" {
		c.author = "Agente"
	}
	now := o.Now
	if now.IsZero() {
		now = time.Now()
	}
	c.date = now.UTC().Format("2006-01-02T15:04:05Z")
	max := 0
	for _, m := range reWID.FindAllStringSubmatch(doc, -1) {
		if n, _ := strconv.Atoi(m[1]); n > max {
			max = n
		}
	}
	c.nextID = max + 1
	return c
}

func (c *redCtx) id() int { n := c.nextID; c.nextID++; return n }

func (c *redCtx) mark(tag string) string {
	return `<w:` + tag + ` w:id="` + itoa(c.id()) + `" w:author="` + esc(c.author) + `" w:date="` + c.date + `">`
}

// ---- paragraph items ----

type titem struct {
	raw  string // original XML (opaque items and untouched runs)
	wrap string // open tag of the w:ins that holds the run ("" = a plain run)
	open string // <w:r ...> open tag
	rpr  string
	text []rune
	run  bool // a simple run: rPr + one w:t (its text is visible and can be split)
	vis  bool // takes part in the visible text
	del  bool // to be written as a deletion
	ins  string
}

var (
	reTagTok  = regexp.MustCompile(`<(/?)([A-Za-z0-9]+:[A-Za-z0-9]+)(?:\s[^>]*?)?(/?)>`)
	reRunOpen = regexp.MustCompile(`^<w:r(?:\s[^>]*)?>`)
	reRPr     = regexp.MustCompile(`(?s)^<w:rPr(?:\s[^>]*)?/>|^<w:rPr(?:\s[^>]*)?>.*?</w:rPr>`)
	reOnlyT   = regexp.MustCompile(`^<w:t(?:\s[^>]*)?>([^<]*)</w:t>$`)
)

// splitChildren returns the top-level elements of an XML fragment.
func splitChildren(s string) []string {
	var out []string
	depth, start := 0, -1
	for _, m := range reTagTok.FindAllStringSubmatchIndex(s, -1) {
		closing := m[3] > m[2]
		selfc := m[7] > m[6]
		if !closing && depth == 0 {
			start = m[0]
		}
		switch {
		case selfc && !closing:
			if depth == 0 {
				out = append(out, s[start:m[1]])
			}
		case closing:
			depth--
			if depth == 0 && start >= 0 {
				out = append(out, s[start:m[1]])
			}
		default:
			depth++
		}
	}
	return out
}

func parseRun(raw string) (titem, bool) {
	it := titem{raw: raw}
	open := reRunOpen.FindString(raw)
	if open == "" || !strings.HasSuffix(raw, "</w:r>") || strings.HasSuffix(open, "/>") {
		return it, false
	}
	inner := raw[len(open) : len(raw)-len("</w:r>")]
	rpr := reRPr.FindString(inner)
	rest := inner[len(rpr):]
	m := reOnlyT.FindStringSubmatch(rest)
	if m == nil {
		return it, false
	}
	it.open, it.rpr, it.run, it.vis = open, rpr, true, true
	it.text = []rune(html.UnescapeString(m[1]))
	return it, true
}

// parseParaItems splits a w:p into its properties and its items.
func parseParaItems(p string) (head string, items []titem, tail string, ok bool) {
	oe := strings.Index(p, ">")
	if oe < 0 || !strings.HasSuffix(p, "</w:p>") {
		return "", nil, "", false
	}
	head = p[:oe+1]
	inner := p[oe+1 : len(p)-len("</w:p>")]
	tail = "</w:p>"
	for _, ch := range splitChildren(inner) {
		switch {
		case strings.HasPrefix(ch, "<w:pPr"):
			head += ch
		case strings.HasPrefix(ch, "<w:r>") || strings.HasPrefix(ch, "<w:r "):
			if it, ok := parseRun(ch); ok {
				items = append(items, it)
			} else {
				items = append(items, titem{raw: ch})
			}
		case (strings.HasPrefix(ch, "<w:ins ") || strings.HasPrefix(ch, "<w:ins>")) && strings.HasSuffix(ch, "</w:ins>"):
			oe := strings.Index(ch, ">")
			wrap := ch[:oe+1]
			inner := ch[oe+1 : len(ch)-len("</w:ins>")]
			kids := splitChildren(inner)
			allRuns := len(kids) > 0
			var its []titem
			for _, k := range kids {
				it, ok := parseRun(k)
				if !ok {
					allRuns = false
					break
				}
				it.wrap = wrap
				its = append(its, it)
			}
			if allRuns {
				items = append(items, its...)
			} else {
				items = append(items, titem{raw: ch})
			}
		default:
			items = append(items, titem{raw: ch})
		}
	}
	return head, items, tail, true
}

func visibleText(items []titem) string {
	var b strings.Builder
	for _, it := range items {
		if it.vis {
			b.WriteString(string(it.text))
		}
	}
	return b.String()
}

func (it titem) with(text []rune) titem { n := it; n.text = text; n.raw = ""; return n }

// splitAt makes a run boundary at visible rune offset pos.
func splitAt(items []titem, pos int) []titem {
	at := 0
	for i, it := range items {
		if !it.vis {
			continue
		}
		n := len(it.text)
		if pos > at && pos < at+n {
			a, b := it.with(it.text[:pos-at]), it.with(it.text[pos-at:])
			out := append([]titem(nil), items[:i]...)
			out = append(out, a, b)
			return append(out, items[i+1:]...)
		}
		at += n
	}
	return items
}

func (c *redCtx) runXML(rpr, open, text string, deleted bool) string {
	if open == "" {
		open = "<w:r>"
	}
	tag := "w:t"
	if deleted {
		tag = "w:delText"
	}
	return open + rpr + `<` + tag + ` xml:space="preserve">` + esc(text) + `</` + tag + `></w:r>`
}

func (it titem) xml() string {
	if it.raw != "" {
		return it.raw
	}
	return it.open + it.rpr + `<w:t xml:space="preserve">` + esc(string(it.text)) + `</w:t></w:r>`
}

// render writes the items back. A wrapper shared by several runs is written once per run with a fresh id when the
// id was already used in this paragraph (ids must stay unique).
func (c *redCtx) render(head string, items []titem, tail string) string {
	var b strings.Builder
	b.WriteString(head)
	seen := map[string]bool{}
	wrapTag := func(w string) string {
		if seen[w] {
			return reWID.ReplaceAllString(w, ` w:id="`+itoa(c.id())+`"`)
		}
		seen[w] = true
		return w
	}
	for _, it := range items {
		switch {
		case it.ins != "":
			b.WriteString(it.ins)
		case it.del:
			d := c.mark("del") + c.runXML(it.rpr, it.open, string(it.text), true) + `</w:del>`
			if it.wrap != "" {
				d = wrapTag(it.wrap) + d + `</w:ins>`
			}
			b.WriteString(d)
		case it.wrap != "":
			b.WriteString(wrapTag(it.wrap) + it.xml() + `</w:ins>`)
		default:
			b.WriteString(it.xml())
		}
	}
	b.WriteString(tail)
	return b.String()
}

// itemRange gives the index range [lo,hi] of the items whose visible text lies inside [s,e).
func itemRange(items []titem, s, e int) (lo, hi int) {
	lo, hi = -1, -1
	at := 0
	for i, it := range items {
		if !it.vis {
			continue
		}
		n := len(it.text)
		if n > 0 && at >= s && at+n <= e {
			if lo < 0 {
				lo = i
			}
			hi = i
		}
		at += n
	}
	return
}

// itemEndingAt is the index of the visible item that ends at offset pos (-1: pos is the start).
func itemEndingAt(items []titem, pos int) int {
	at, last := 0, -1
	for i, it := range items {
		if !it.vis {
			continue
		}
		at += len(it.text)
		if at <= pos && len(it.text) > 0 {
			last = i
		}
	}
	return last
}

func (c *redCtx) insXML(rpr, text string) string {
	return c.mark("ins") + c.runXML(rpr, "", text, false) + `</w:ins>`
}

// trackedSpan replaces runes [s,e) of the paragraph with nw as a tracked change (e == s inserts; nw == "" deletes).
func (c *redCtx) trackedSpan(p string, s, e int, nw string) (string, bool) {
	head, items, tail, ok := parseParaItems(p)
	if !ok {
		return p, false
	}
	items = splitAt(splitAt(items, s), e)
	lo, hi := itemRange(items, s, e)
	switch {
	case e > s && lo < 0:
		return p, false
	case e > s:
		rpr := items[lo].rpr
		for i := lo; i <= hi; i++ {
			if items[i].run && items[i].vis {
				items[i].del, items[i].vis = true, false
			}
		}
		if nw != "" {
			ins := titem{ins: c.insXML(rpr, nw)}
			items = append(items[:hi+1], append([]titem{ins}, items[hi+1:]...)...)
		}
	default: // pure insertion at offset s
		if nw == "" {
			return p, false
		}
		prev := itemEndingAt(items, s)
		rpr := ""
		if prev >= 0 {
			rpr = items[prev].rpr
		} else {
			for _, it := range items {
				if it.run {
					rpr = it.rpr
					break
				}
			}
		}
		ins := titem{ins: c.insXML(rpr, nw)}
		items = append(items[:prev+1], append([]titem{ins}, items[prev+1:]...)...)
	}
	return c.render(head, items, tail), true
}

// commentSpan anchors a comment on runes [s,e) of the paragraph.
func (c *redCtx) commentSpan(p string, s, e int, text string) (string, bool) {
	head, items, tail, ok := parseParaItems(p)
	if !ok {
		return p, false
	}
	items = splitAt(splitAt(items, s), e)
	lo, hi := itemRange(items, s, e)
	if lo < 0 {
		return p, false
	}
	id := c.id()
	c.comments = append(c.comments, redComment{id: id, text: text})
	start := titem{ins: `<w:commentRangeStart w:id="` + itoa(id) + `"/>`}
	end := titem{ins: `<w:commentRangeEnd w:id="` + itoa(id) + `"/><w:r><w:rPr><w:rStyle w:val="CommentReference"/></w:rPr><w:commentReference w:id="` + itoa(id) + `"/></w:r>`}
	out := append([]titem(nil), items[:lo]...)
	out = append(out, start)
	out = append(out, items[lo:hi+1]...)
	out = append(out, end)
	out = append(out, items[hi+1:]...)
	return c.render(head, out, tail), true
}

// ---- operations ----

// trackedOps tells whether an op of a docx edit is written as a tracked change.
func trackedOp(op Op, o EditOptions) bool {
	if v, ok := op["tracked"].(bool); ok {
		return v
	}
	return o.TrackedDefault
}

// docxFind runs fn on every paragraph that holds old (last to first, last occurrence first) after checking the count.
func docxFind(doc string, old string, want, i int, fn func(p string, s, e int) (string, bool)) (string, *EditError) {
	paras := parseParas(doc)
	var texts []string
	found := 0
	for _, p := range paras {
		t := paraVisible(doc[p.start:p.end])
		texts = append(texts, t)
		found += strings.Count(t, old)
	}
	if e := checkCount(i, found, want, "old"); e != nil {
		e.Msg += " (a docx match must lie inside one paragraph)"
		return "", e
	}
	oldLen := utf8.RuneCountInString(old)
	for k := len(paras) - 1; k >= 0; k-- {
		if !strings.Contains(texts[k], old) {
			continue
		}
		ps := doc[paras[k].start:paras[k].end]
		var offs []int
		for from := 0; ; {
			j := strings.Index(texts[k][from:], old)
			if j < 0 {
				break
			}
			offs = append(offs, utf8.RuneCountInString(texts[k][:from+j]))
			from += j + len(old)
		}
		for x := len(offs) - 1; x >= 0; x-- {
			var ok bool
			if ps, ok = fn(ps, offs[x], offs[x]+oldLen); !ok {
				return "", &EditError{Code: CodeInvalidResult, Op: i, Msg: "op " + itoa(i) + ": the text sits in a part of the paragraph a tracked change cannot reach (a field or a hyperlink); edit it without tracking or choose other text"}
			}
		}
		doc = doc[:paras[k].start] + ps + doc[paras[k].end:]
	}
	return doc, nil
}

func paraVisible(p string) string {
	_, items, _, ok := parseParaItems(p)
	if !ok {
		return ""
	}
	return visibleText(items)
}

func (c *redCtx) opReplace(doc string, op Op, i int, del bool) (string, *EditError) {
	old, ok := op.str("old")
	if !ok || old == "" {
		return "", editBad(i, "%s needs a non-empty old text", map[bool]string{true: "delete", false: "replace"}[del])
	}
	nw := ""
	if !del {
		if nw, ok = op.str("new"); !ok {
			return "", editBad(i, "replace needs new (use \"\" to remove the text)")
		}
	}
	if e := oneLineErr(i, "old", old); e != nil {
		return "", e
	}
	if e := oneLineErr(i, "new", nw); e != nil {
		return "", e
	}
	want, e := op.expected(i)
	if e != nil {
		return "", e
	}
	nw = cleanText(nw)
	return docxFind(doc, old, want, i, func(p string, s, e int) (string, bool) { return c.trackedSpan(p, s, e, nw) })
}

func (c *redCtx) opInsert(doc string, op Op, i int, after bool) (string, *EditError) {
	anchor, ok := op.str("anchor")
	if !ok || anchor == "" {
		return "", editBad(i, "insert needs a non-empty anchor (the text to insert next to)")
	}
	t, ok := op.str("text")
	if !ok || t == "" {
		return "", editBad(i, "insert needs text")
	}
	if e := oneLineErr(i, "anchor", anchor); e != nil {
		return "", e
	}
	if e := oneLineErr(i, "text", t); e != nil {
		return "", e
	}
	want, e := op.expected(i)
	if e != nil {
		return "", e
	}
	t = cleanText(t)
	return docxFind(doc, anchor, want, i, func(p string, s, e int) (string, bool) {
		at := s
		if after {
			at = e
		}
		return c.trackedSpan(p, at, at, t)
	})
}

func (c *redCtx) opComment(doc string, op Op, i int) (string, *EditError) {
	on, ok := op.str("on")
	if !ok || on == "" {
		return "", editBad(i, "comment needs on (the text the comment is about)")
	}
	t, ok := op.str("text")
	if !ok || strings.TrimSpace(t) == "" {
		return "", editBad(i, "comment needs text")
	}
	if e := oneLineErr(i, "on", on); e != nil {
		return "", e
	}
	want, e := op.expected(i)
	if e != nil {
		return "", e
	}
	t = shorten(cleanText(t), 4000)
	return docxFind(doc, on, want, i, func(p string, s, e int) (string, bool) { return c.commentSpan(p, s, e, t) })
}

func (c *redCtx) opSetHeading(doc string, op Op, i int, plain func() (string, *EditError)) (string, *EditError) {
	nw, ok := op.str("text")
	if !ok || strings.TrimSpace(nw) == "" {
		return "", editBad(i, "set_heading needs text")
	}
	old, hasOld := op.str("old")
	if !hasOld || old == "" {
		return plain() // by index: not tracked
	}
	paras := parseParas(doc)
	var hit []int
	for k, p := range paras {
		if p.heading && strings.TrimSpace(paraVisible(doc[p.start:p.end])) == strings.TrimSpace(old) {
			hit = append(hit, k)
		}
	}
	if e := checkCount(i, len(hit), 1, "heading"); e != nil {
		return "", e
	}
	p := paras[hit[0]]
	ps := doc[p.start:p.end]
	n := utf8.RuneCountInString(paraVisible(ps))
	out, ok := c.trackedSpan(ps, 0, n, oneLine(nw, 300))
	if !ok {
		return "", &EditError{Code: CodeInvalidResult, Op: i, Msg: "op " + itoa(i) + ": the heading cannot be changed as a tracked change"}
	}
	return doc[:p.start] + out + doc[p.end:], nil
}

func (c *redCtx) appendTracked(doc, text string, i int) (string, *EditError) {
	var x strings.Builder
	for _, ln := range strings.Split(cleanText(text), "\n") {
		if strings.TrimSpace(ln) == "" {
			continue
		}
		x.WriteString(`<w:p><w:pPr><w:rPr>` + strings.TrimSuffix(c.mark("ins"), ">") + `/></w:rPr></w:pPr>` + c.insXML("", ln) + `</w:p>`)
	}
	at := strings.LastIndex(doc, "<w:sectPr")
	if end := strings.LastIndex(doc, "</w:body>"); at < 0 || (end >= 0 && at > end) {
		at = end
	}
	if at < 0 {
		return "", &EditError{Code: CodeUnsupported, Op: i, Msg: "the document body was not found"}
	}
	return doc[:at] + x.String() + doc[at:], nil
}

// commentsPart writes the comments the edit created into the package parts (creating word/comments.xml, its
// relationship and its content type when the document has none). It works on a pkg.
func (c *redCtx) writeComments(p *pkg) {
	if len(c.comments) == 0 {
		return
	}
	var b strings.Builder
	initials := "AI"
	if r := []rune(c.author); len(r) > 0 {
		initials = strings.ToUpper(string(r[:1]))
	}
	for _, cm := range c.comments {
		b.WriteString(`<w:comment w:id="` + itoa(cm.id) + `" w:author="` + esc(c.author) + `" w:date="` + c.date + `" w:initials="` + esc(initials) + `">`)
		for _, ln := range strings.Split(cm.text, "\n") {
			b.WriteString(`<w:p><w:r><w:t xml:space="preserve">` + esc(ln) + `</w:t></w:r></w:p>`)
		}
		b.WriteString(`</w:comment>`)
	}
	const part = "word/comments.xml"
	if p.has(part) {
		x := string(p.parts[part])
		if i := strings.LastIndex(x, "</w:comments>"); i >= 0 {
			p.parts[part] = []byte(x[:i] + b.String() + x[i:])
			return
		}
	}
	p.set(part, []byte(hdr+`<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">`+b.String()+`</w:comments>`))
	p.addOverride(part, "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml")
	if !p.has("word/_rels/document.xml.rels") {
		p.writeRels("word/document.xml", nil)
	}
	p.addRel("word/document.xml", relNS+"comments", part)
}

// ---- reading and resolving changes ----

// Change is one tracked change or comment of a document.
type Change struct {
	ID     int    `json:"id"`
	Kind   string `json:"kind"` // insertion | deletion | comment
	Author string `json:"author"`
	Date   string `json:"date"`
	Text   string `json:"text"`
}

var (
	reInsEl    = regexp.MustCompile(`(?s)<w:ins\s[^>]*[^/]>(.*?)</w:ins>`)
	reDelEl    = regexp.MustCompile(`(?s)<w:del\s[^>]*[^/]>(.*?)</w:del>`)
	reAuthor   = regexp.MustCompile(`\sw:author="([^"]*)"`)
	reDate     = regexp.MustCompile(`\sw:date="([^"]*)"`)
	reWT       = regexp.MustCompile(`<w:(?:t|delText)(?:\s[^>]*)?>([^<]*)</w:(?:t|delText)>`)
	reCommentE = regexp.MustCompile(`(?s)<w:comment\s[^>]*[^/]>(.*?)</w:comment>`)
)

func openTag(el string) string { return el[:strings.Index(el, ">")+1] }

func elText(s string) string {
	var b strings.Builder
	for _, m := range reWT.FindAllStringSubmatch(s, -1) {
		b.WriteString(html.UnescapeString(m[1]))
	}
	return b.String()
}

// ListChanges lists the tracked changes and comments of a docx in document order.
func ListChanges(data []byte) ([]Change, error) {
	p, perr := readPkg(data)
	if perr != nil {
		return nil, &Error{Code: perr.code, Msg: perr.msg}
	}
	doc, ok := p.parts[docxMainPart]
	if !ok {
		return nil, &Error{Code: CodeUnsupported, Msg: "this is not a Word document"}
	}
	var out []Change
	x := string(doc)
	type pos struct {
		at int
		c  Change
	}
	var all []pos
	add := func(re *regexp.Regexp, kind string) {
		for _, m := range re.FindAllStringSubmatchIndex(x, -1) {
			ot := openTag(x[m[0]:m[1]])
			id, _ := strconv.Atoi(attrOf(reWIDa, ot))
			all = append(all, pos{m[0], Change{ID: id, Kind: kind, Author: html.UnescapeString(attrOf(reAuthor, ot)), Date: attrOf(reDate, ot), Text: shorten(elText(x[m[2]:m[3]]), 2000)}})
		}
	}
	add(reInsEl, "insertion")
	add(reDelEl, "deletion")
	// a deletion nested inside an insertion is listed once, as the deletion
	sort.Slice(all, func(i, j int) bool { return all[i].at < all[j].at })
	for _, a := range all {
		out = append(out, a.c)
	}
	if cx, ok := p.parts["word/comments.xml"]; ok {
		for _, m := range reCommentE.FindAllStringSubmatchIndex(string(cx), -1) {
			s := string(cx)
			ot := openTag(s[m[0]:m[1]])
			id, _ := strconv.Atoi(attrOf(reWIDa, ot))
			out = append(out, Change{ID: id, Kind: "comment", Author: html.UnescapeString(attrOf(reAuthor, ot)), Date: attrOf(reDate, ot), Text: shorten(elText(s[m[2]:m[3]]), 4000)})
		}
	}
	return out, nil
}

var (
	reMarkIns = regexp.MustCompile(`<w:ins\s[^>]*/>`)
	reInsPara = regexp.MustCompile(`(?s)<w:p(?:\s[^>/]*)?><w:pPr>(?:<w:[A-Za-z]+(?:\s[^>]*)?/>)*<w:rPr><w:ins\s[^>]*/></w:rPr></w:pPr>.*?</w:p>`)
)

var reWIDa = regexp.MustCompile(`\sw:id="(\d+)"`)

// ResolveChanges accepts or rejects tracked changes (ids empty: all of them) and returns the new file and how many
// were resolved. Formatting changes and paragraph-mark changes are left as they are.
func ResolveChanges(data []byte, accept bool, ids []int) ([]byte, int, error) {
	p, perr := readPkg(data)
	if perr != nil {
		return nil, 0, &Error{Code: perr.code, Msg: perr.msg}
	}
	raw, ok := p.parts[docxMainPart]
	if !ok {
		return nil, 0, &Error{Code: CodeUnsupported, Msg: "this is not a Word document"}
	}
	sel := map[int]bool{}
	for _, id := range ids {
		sel[id] = true
	}
	picked := func(el string) bool {
		if len(sel) == 0 {
			return true
		}
		id, _ := strconv.Atoi(attrOf(reWIDa, openTag(el)))
		return sel[id]
	}
	n := 0
	x := string(raw)
	drop := func(re *regexp.Regexp) {
		x = re.ReplaceAllStringFunc(x, func(el string) string {
			if !picked(el) {
				return el
			}
			n++
			return ""
		})
	}
	unwrap := func(re *regexp.Regexp, tag string, toText bool) {
		x = re.ReplaceAllStringFunc(x, func(el string) string {
			if !picked(el) {
				return el
			}
			n++
			inner := el[strings.Index(el, ">")+1 : len(el)-len("</w:"+tag+">")]
			if toText {
				inner = strings.NewReplacer("<w:delText>", "<w:t>", "</w:delText>", "</w:t>").Replace(inner)
				inner = regexp.MustCompile(`<w:delText(\s[^>]*)?>`).ReplaceAllString(inner, `<w:t$1>`)
			}
			return inner
		})
	}
	if accept {
		drop(reDelEl)
		unwrap(reInsEl, "ins", false)
		keep := n
		drop(reMarkIns) // the paragraph-mark insertions: the paragraph simply stays
		n = keep
	} else {
		// a paragraph that was inserted goes away with its text
		x = reInsPara.ReplaceAllStringFunc(x, func(el string) string {
			m := reMarkIns.FindString(el)
			if !picked(m) {
				return el
			}
			n++
			return ""
		})
		drop(reInsEl)
		unwrap(reDelEl, "del", true)
	}
	p.parts[docxMainPart] = []byte(x)
	out, err := p.bytes()
	if err != nil {
		return nil, 0, &Error{Code: "build_failed", Msg: "could not write the document"}
	}
	return out, n, nil
}
