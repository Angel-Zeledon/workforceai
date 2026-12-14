package officedoc

import (
	"encoding/json"
	"html"
	"regexp"
	"strings"
	"unicode/utf8"
)

// PPTX edits are made in place: slides are changed one by one, every other part of the package (master, layouts,
// theme, media, the slides an operation does not name) is copied byte for byte, so the company template and the
// original slides survive.
//
//	replace       {old, new, count?, slide?}   text inside one paragraph of a slide (all slides, or only slide N)
//	add_slide     {slide: {...}, at?}          a new slide in the template's layouts (end, or at position `at`)
//	remove_slide  {index}
//	move_slide    {from, to}
//	set_notes     {index, text}                speaker notes
//	set_title     {index, text}
//	set_bullets   {index, items: [...]}

var (
	reParaA    = regexp.MustCompile(`(?s)<a:p(?:\s[^>/]*)?>.*?</a:p>`)
	reRunTextA = regexp.MustCompile(`<a:t(?:\s[^>]*)?>([^<]*)</a:t>`)
	reTxBody   = regexp.MustCompile(`(?s)<p:txBody>.*?</p:txBody>`)
)

func editPPTX(data []byte, ops []Op) ([]byte, *EditError) {
	p, perr := readPkg(data)
	if perr != nil {
		return nil, &EditError{Code: perr.code, Msg: perr.msg}
	}
	pr, err := openPres(p)
	if err != nil {
		return nil, &EditError{Code: CodeUnsupported, Msg: err.Error()}
	}
	for n, op := range ops {
		i := n + 1
		kind, _ := op.str("op")
		var e *EditError
		switch kind {
		case "replace":
			e = pr.opReplace(op, i)
		case "add_slide":
			e = pr.opAddSlide(op, i)
		case "remove_slide":
			e = pr.opRemoveSlide(op, i)
		case "move_slide":
			e = pr.opMoveSlide(op, i)
		case "set_notes":
			e = pr.opSetNotes(op, i)
		case "set_title":
			e = pr.opSetText(op, i, true)
		case "set_bullets":
			e = pr.opSetText(op, i, false)
		default:
			return nil, editBad(i, "unknown op %q for a pptx file (replace, add_slide, remove_slide, move_slide, set_notes, set_title, set_bullets)", kind)
		}
		if e != nil {
			return nil, e
		}
	}
	out, err := pr.save()
	if err != nil {
		return nil, &EditError{Code: CodeInvalidResult, Msg: "could not write the presentation"}
	}
	return out, nil
}

func (pr *pres) slideAt(op Op, key string, i int) (slideRef, int, *EditError) {
	sl := pr.slides()
	n, ok := argIndex(op[key])
	if !ok {
		return slideRef{}, 0, editBad(i, "%s is required: the slide number (1-based)", key)
	}
	if n < 1 || n > len(sl) {
		return slideRef{}, 0, &EditError{Code: CodeNotFound, Op: i, Msg: "op " + itoa(i) + ": the presentation has " + itoa(len(sl)) + " slide(s); " + key + " is 1-based"}
	}
	return sl[n-1], n - 1, nil
}

func (pr *pres) opAddSlide(op Op, i int) *EditError {
	raw, ok := op["slide"]
	if !ok {
		return editBad(i, "add_slide needs slide: {title, bullets, ...}")
	}
	b, _ := json.Marshal(raw)
	var s Slide
	if json.Unmarshal(b, &s) != nil {
		return editBad(i, "slide must be an object")
	}
	if _, err := s.normalize(i); err != nil {
		return editBad(i, "%s", err.(*Error).Msg)
	}
	if s.Image != nil && len(s.Image.Data) == 0 {
		return editBad(i, "an image in an edit needs data_base64")
	}
	if len(pr.slides()) >= MaxSlides {
		return editBad(i, "the presentation already has %d slides", MaxSlides)
	}
	at, _ := argIndex(op["at"])
	if err := pr.addSlide(s, at, false); err != nil {
		if e, ok := err.(*Error); ok {
			return editBad(i, "%s", e.Msg)
		}
		return editBad(i, "the slide could not be added")
	}
	return nil
}

func (pr *pres) opRemoveSlide(op Op, i int) *EditError {
	_, idx, e := pr.slideAt(op, "index", i)
	if e != nil {
		return e
	}
	if len(pr.slides()) == 1 {
		return editBad(i, "a presentation needs at least one slide")
	}
	pr.removeSlide(idx)
	return nil
}

func (pr *pres) opMoveSlide(op Op, i int) *EditError {
	_, from, e := pr.slideAt(op, "from", i)
	if e != nil {
		return e
	}
	_, to, e := pr.slideAt(op, "to", i)
	if e != nil {
		return e
	}
	sl := pr.slides()
	s := sl[from]
	rest := append(append([]slideRef(nil), sl[:from]...), sl[from+1:]...)
	out := append(append(append([]slideRef(nil), rest[:to]...), s), rest[to:]...)
	pr.setSlideList(out)
	return nil
}

func (pr *pres) opSetNotes(op Op, i int) *EditError {
	s, _, e := pr.slideAt(op, "index", i)
	if e != nil {
		return e
	}
	t, ok := op.str("text")
	if !ok {
		return editBad(i, "set_notes needs text")
	}
	if err := pr.setNotes(s.part, shorten(cleanText(t), MaxNotesRunes)); err != nil {
		return editBad(i, "the notes could not be written")
	}
	return nil
}

// opSetText replaces the paragraphs of the title (title=true) or of the body placeholder.
func (pr *pres) opSetText(op Op, i int, title bool) *EditError {
	s, _, e := pr.slideAt(op, "index", i)
	if e != nil {
		return e
	}
	var paras string
	if title {
		t, ok := op.str("text")
		if !ok || strings.TrimSpace(t) == "" {
			return editBad(i, "set_title needs text")
		}
		if e := oneLineErr(i, "text", t); e != nil {
			return e
		}
		paras = apara(oneLine(t, 300), "")
	} else {
		raw, ok := op["items"].([]any)
		if !ok || len(raw) == 0 || len(raw) > MaxSlideBullets {
			return editBad(i, "set_bullets needs items: a list of 1 to %d texts", MaxSlideBullets)
		}
		var items []string
		for _, x := range raw {
			s, _ := x.(string)
			lead := len(s) - len(strings.TrimLeft(s, " \t"))
			s = oneLine(s, 500)
			if lead >= 2 {
				s = "\t" + s
			}
			items = append(items, s)
		}
		paras = bulletParas(items, true)
	}
	x := string(pr.p.parts[s.part])
	for _, sp := range reSpBlock.FindAllString(x, -1) {
		ph := parsePH(sp)
		if ph == nil {
			continue
		}
		isTitle := ph.typ == "title" || ph.typ == "ctrTitle"
		isBody := ph.typ == "" || ph.typ == "body" || ph.typ == "obj"
		if (title && !isTitle) || (!title && !isBody) {
			continue
		}
		nsp := reTxBody.ReplaceAllLiteralString(sp, `<p:txBody><a:bodyPr/><a:lstStyle/>`+paras+`</p:txBody>`)
		pr.p.parts[s.part] = []byte(strings.Replace(x, sp, nsp, 1))
		return nil
	}
	what := "body placeholder"
	if title {
		what = "title placeholder"
	}
	return &EditError{Code: CodeNotFound, Op: i, Msg: "op " + itoa(i) + ": the slide has no " + what + " (use replace, or add a new slide)"}
}

type arun struct {
	start, end int
	text       []rune
	changed    bool
}

func (pr *pres) opReplace(op Op, i int) *EditError {
	old, ok := op.str("old")
	if !ok || old == "" {
		return editBad(i, "replace needs a non-empty old text")
	}
	nw, ok := op.str("new")
	if !ok {
		return editBad(i, "replace needs new (use \"\" to remove the text)")
	}
	if e := oneLineErr(i, "old", old); e != nil {
		return e
	}
	if e := oneLineErr(i, "new", nw); e != nil {
		return e
	}
	nw = cleanText(nw)
	want, e := op.expected(i)
	if e != nil {
		return e
	}
	sl := pr.slides()
	only := -1
	if v, ok := op["slide"]; ok && v != nil {
		n, ok := argIndex(v)
		if !ok || n < 1 || n > len(sl) {
			return &EditError{Code: CodeNotFound, Op: i, Msg: "op " + itoa(i) + ": the presentation has " + itoa(len(sl)) + " slide(s); slide is 1-based"}
		}
		only = n - 1
	}
	found := 0
	for k, s := range sl {
		if only >= 0 && k != only {
			continue
		}
		for _, loc := range reParaA.FindAllString(string(pr.p.parts[s.part]), -1) {
			found += strings.Count(paraTextA(loc), old)
		}
	}
	if e := checkCount(i, found, want, "old"); e != nil {
		e.Msg += " (a pptx match must lie inside one paragraph of a slide)"
		return e
	}
	for k, s := range sl {
		if only >= 0 && k != only {
			continue
		}
		x := string(pr.p.parts[s.part])
		var b strings.Builder
		last := 0
		for _, loc := range reParaA.FindAllStringIndex(x, -1) {
			ps := x[loc[0]:loc[1]]
			t := paraTextA(ps)
			if !strings.Contains(t, old) {
				continue
			}
			var runs []xrun
			for _, m := range reRunTextA.FindAllStringSubmatchIndex(ps, -1) {
				runs = append(runs, xrun{start: m[0], end: m[1], text: []rune(html.UnescapeString(ps[m[2]:m[3]]))})
			}
			var offs []int
			for from := 0; ; {
				j := strings.Index(t[from:], old)
				if j < 0 {
					break
				}
				offs = append(offs, utf8.RuneCountInString(t[:from+j]))
				from += j + len(old)
			}
			oldLen := utf8.RuneCountInString(old)
			for z := len(offs) - 1; z >= 0; z-- {
				replaceSpan(runs, offs[z], offs[z]+oldLen, []rune(nw))
			}
			for z := len(runs) - 1; z >= 0; z-- {
				if runs[z].changed {
					ps = ps[:runs[z].start] + `<a:t>` + esc(string(runs[z].text)) + `</a:t>` + ps[runs[z].end:]
				}
			}
			b.WriteString(x[last:loc[0]])
			b.WriteString(ps)
			last = loc[1]
		}
		b.WriteString(x[last:])
		pr.p.parts[s.part] = []byte(b.String())
	}
	return nil
}

func paraTextA(p string) string {
	var b strings.Builder
	for _, m := range reRunTextA.FindAllStringSubmatch(p, -1) {
		b.WriteString(html.UnescapeString(m[1]))
	}
	return b.String()
}

// ---- reading ----

// SlideText is what a person (or an agent) reads of one slide.
type SlideText struct {
	Index int      `json:"index"`
	Title string   `json:"title"`
	Lines []string `json:"lines"`
	Notes string   `json:"notes,omitempty"`
}

// ExtractPPTX reads the text of every slide in order (titles, body text, table cells, speaker notes).
func ExtractPPTX(data []byte) ([]SlideText, error) {
	p, perr := readPkg(data)
	if perr != nil {
		return nil, &Error{Code: perr.code, Msg: perr.msg}
	}
	pr, err := openPres(p)
	if err != nil {
		return nil, err
	}
	var out []SlideText
	for i, s := range pr.slides() {
		x := string(p.parts[s.part])
		st := SlideText{Index: i + 1}
		used := map[string]bool{}
		for _, sp := range reSpBlock.FindAllString(x, -1) {
			ph := parsePH(sp)
			if st.Title == "" && ((ph != nil && (ph.typ == "title" || ph.typ == "ctrTitle")) || (ph == nil && strings.Contains(sp, `name="Title `))) {
				st.Title = strings.TrimSpace(strings.Join(paraTexts(sp), " "))
				used[sp] = true
			}
		}
		for _, sp := range reSpBlock.FindAllString(x, -1) {
			if used[sp] {
				continue
			}
			st.Lines = append(st.Lines, paraTexts(sp)...)
		}
		// tables: one line per row
		for _, tr := range regexp.MustCompile(`(?s)<a:tr[ >].*?</a:tr>`).FindAllString(x, -1) {
			var cells []string
			for _, tc := range regexp.MustCompile(`(?s)<a:tc[ >].*?</a:tc>`).FindAllString(tr, -1) {
				cells = append(cells, strings.Join(paraTexts(tc), " "))
			}
			st.Lines = append(st.Lines, strings.Join(cells, " | "))
		}
		if r, ok := p.relOfType(s.part, "notesSlide"); ok {
			nx := string(p.parts[resolvePart(s.part, r.target)])
			for _, sp := range reSpBlock.FindAllString(nx, -1) {
				if ph := parsePH(sp); ph != nil && ph.typ == "body" {
					st.Notes = strings.Join(paraTexts(sp), "\n")
				}
			}
		}
		out = append(out, st)
	}
	return out, nil
}

func paraTexts(block string) []string {
	var out []string
	for _, ps := range reParaA.FindAllString(block, -1) {
		if t := strings.TrimSpace(paraTextA(ps)); t != "" {
			out = append(out, t)
		}
	}
	return out
}

// DeckText renders ExtractPPTX as plain text with "[slide N]" markers (what an agent reads).
func DeckText(data []byte) (string, error) {
	sl, err := ExtractPPTX(data)
	if err != nil {
		return "", err
	}
	var b strings.Builder
	for _, s := range sl {
		b.WriteString("[slide " + itoa(s.Index) + "] " + s.Title + "\n")
		for _, l := range s.Lines {
			b.WriteString(l + "\n")
		}
		if s.Notes != "" {
			b.WriteString("(notes) " + s.Notes + "\n")
		}
		b.WriteString("\n")
	}
	return b.String(), nil
}
