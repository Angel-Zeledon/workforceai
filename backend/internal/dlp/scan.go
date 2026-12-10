package dlp

import (
	"encoding/base64"
	"encoding/hex"
	"fmt"
	"html"
	"net/url"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"

	"aiworkforce/backend/internal/sanitize"
	"aiworkforce/backend/internal/textfold"
)

// The scan of one text. What a person types is not what a detector sees: a text is first brought to a plain form (lookalike
// letters and digits of other scripts, invisible characters, combining marks), then looked at four ways:
//
//  1. as written (groups of digits, hyphens, spaces);
//  2. spread out (one character per word, dots, slashes between every group);
//  3. decoded: base64, hex, percent-escapes, \uXXXX and &#NN; escapes found inside the text are decoded and scanned again
//     (up to three layers), and the text is also read backwards and through ROT13;
//  4. split over several fields of the same call (the pieces of an IBAN in two arguments).
//
// It does not find what has no pattern: names, free-text health data, or an identifier somebody encrypted. That is said
// on the screen where the rules are written.

const (
	maxDepth       = 3
	maxCandidates  = 256
	maxDecodeBytes = 4 << 20
	maxRunes       = 2 << 20
)

// ohit is a finding in the ORIGINAL runes of a text.
type ohit struct {
	det     string
	a, b    int
	encoded bool
	whole   bool // the finding is the whole text (a credential found by its shape)
}

type budget struct {
	cands, bytes int
	exhausted    bool
}

func (b *budget) take(n int) bool {
	b.cands++
	b.bytes += n
	if b.cands > maxCandidates || b.bytes > maxDecodeBytes {
		b.exhausted = true
		return false
	}
	return true
}

var (
	b64Re   = regexp.MustCompile(`[A-Za-z0-9+/_\-]{16,}={0,2}`)
	hexRe   = regexp.MustCompile(`(?i)(?:0x)?(?:[0-9a-f]{2}){12,}`)
	hexSpRe = regexp.MustCompile(`(?i)(?:\b[0-9a-f]{2}\b[ ,:;]{0,2}){12,}`)
	pctRe   = regexp.MustCompile(`%[0-9A-Fa-f]{2}`)
	escRe   = regexp.MustCompile(`(?i)\\u[0-9a-f]{4}|\\x[0-9a-f]{2}|&#x?[0-9a-f]+;`)
	uEscRe  = regexp.MustCompile(`(?i)\\u([0-9a-f]{4})|\\x([0-9a-f]{2})`)
)

func printable(s string) bool {
	if len(s) < 8 || !utf8.ValidString(s) {
		return false
	}
	ok, n := 0, 0
	for _, r := range s {
		n++
		if unicode.IsPrint(r) || r == '\n' || r == '\t' {
			ok++
		}
	}
	return ok*10 >= n*7
}

func decodeB64(c string) (string, bool) {
	c = strings.TrimRight(c, "=")
	for _, enc := range []*base64.Encoding{base64.RawStdEncoding, base64.RawURLEncoding} {
		if b, err := enc.DecodeString(c); err == nil && printable(string(b)) {
			return string(b), true
		}
	}
	// a stray last character is a truncated group: drop it and try again
	if len(c) > 16 {
		for _, enc := range []*base64.Encoding{base64.RawStdEncoding, base64.RawURLEncoding} {
			if b, err := enc.DecodeString(c[:len(c)-1]); err == nil && printable(string(b)) {
				return string(b), true
			}
		}
	}
	return "", false
}

func decodeHex(c string) (string, bool) {
	c = strings.TrimPrefix(strings.TrimPrefix(c, "0x"), "0X")
	var b strings.Builder
	for _, r := range c {
		if (r >= '0' && r <= '9') || (r >= 'a' && r <= 'f') || (r >= 'A' && r <= 'F') {
			b.WriteRune(r)
		}
	}
	h := b.String()
	if len(h)%2 == 1 {
		h = h[:len(h)-1]
	}
	raw, err := hex.DecodeString(h)
	if err != nil || !printable(string(raw)) {
		return "", false
	}
	return string(raw), true
}

func rot13(s string) string {
	return strings.Map(func(r rune) rune {
		switch {
		case r >= 'a' && r <= 'z':
			return 'a' + (r-'a'+13)%26
		case r >= 'A' && r <= 'Z':
			return 'A' + (r-'A'+13)%26
		}
		return r
	}, s)
}

func reverse(s string) string {
	r := []rune(s)
	for i, j := 0, len(r)-1; i < j; i, j = i+1, j-1 {
		r[i], r[j] = r[j], r[i]
	}
	return string(r)
}

func unescape(s string) string {
	s = uEscRe.ReplaceAllStringFunc(s, func(m string) string {
		n, err := strconv.ParseInt(strings.TrimLeft(m[2:], "0"), 16, 32)
		if err != nil {
			if strings.Trim(m[2:], "0") == "" {
				return "0"
			}
			return m
		}
		return string(rune(n))
	})
	return html.UnescapeString(s)
}

// scanString finds what the wanted detectors (and keywords) see in s. Ranges are in the original runes of s.
func scanString(s string, want map[string]bool, kws []string, depth int, bud *budget) []ohit {
	if s == "" {
		return nil
	}
	if utf8.RuneCountInString(s) > maxRunes {
		bud.exhausted = true
		return nil
	}
	f := fold(s)
	plain := f.String()
	var out []ohit
	for _, h := range direct(plain, want) {
		a, b := f.span(h.a, h.b)
		out = append(out, ohit{det: h.det, a: a, b: b})
	}
	for _, h := range loose(plain, want) {
		a, b := f.span(h.a, h.b)
		out = append(out, ohit{det: h.det, a: a, b: b})
	}
	for _, h := range keywordHits(f, kws) {
		a, b := f.span(h.a, h.b)
		out = append(out, ohit{det: h.det, a: a, b: b})
	}
	if want[DetSecret] && (sanitize.RedactSecrets(s, nil) != s || sanitize.RedactSecrets(plain, nil) != plain) {
		out = append(out, ohit{det: DetSecret, a: 0, b: f.n, whole: true})
	}
	if depth >= maxDepth {
		return out
	}
	sub := func(dec string, a, b int, whole bool) {
		for _, h := range scanString(dec, want, kws, depth+1, bud) {
			out = append(out, ohit{det: h.det, a: a, b: b, encoded: true, whole: whole && h.det == DetSecret})
		}
	}
	// encoded candidates inside the text
	seen := map[string]bool{}
	cand := func(kind string, re *regexp.Regexp, dec func(string) (string, bool)) {
		for _, m := range re.FindAllStringIndex(plain, -1) {
			c := plain[m[0]:m[1]]
			if seen[kind+c] || !bud.take(len(c)) {
				continue
			}
			seen[kind+c] = true
			if d, ok := dec(c); ok {
				br := byteRunes(plain)
				a, b := f.span(br[m[0]], br[m[1]])
				sub(d, a, b, false)
			}
		}
	}
	cand("b64", b64Re, decodeB64)
	cand("hex", hexRe, decodeHex)
	cand("hexsp", hexSpRe, decodeHex)
	// the whole text written in wrapped lines (MIME style) or with spaces inside
	if fields := strings.Fields(plain); len(fields) > 1 && len(plain) >= 24 {
		joined := strings.Join(fields, "")
		if len(joined) >= 16 && b64Re.FindString(joined) == joined && bud.take(len(joined)) {
			if d, ok := decodeB64(joined); ok {
				sub(d, 0, f.n, false)
			}
		}
	}
	// whole-text transformations
	whole := func(t string) { sub(t, 0, f.n, false) }
	if pctRe.MatchString(plain) {
		if u, err := url.PathUnescape(plain); err == nil && u != plain && bud.take(len(u)) {
			whole(u)
		}
	}
	if escRe.MatchString(plain) {
		if u := unescape(plain); u != plain && bud.take(len(u)) {
			whole(u)
		}
	}
	if depth == 0 {
		// backwards and ROT13 only for the identifiers that have a checksum (a reversed sentence says nothing)
		strict := map[string]bool{}
		for _, d := range []string{DetIBAN, DetCLABE, DetCard, DetCURP, DetRFC, DetDNI} {
			strict[d] = want[d]
		}
		for _, t := range []string{reverse(plain), rot13(plain)} {
			for _, h := range direct(t, strict) {
				out = append(out, ohit{det: h.det, a: 0, b: f.n, encoded: true})
			}
		}
	}
	return out
}

// keywordHits finds the department's reserved words, ignoring case, accents and the spreading of the letters.
func keywordHits(f folded, kws []string) []hit {
	if len(kws) == 0 {
		return nil
	}
	low := make([]rune, len(f.r))
	for i, r := range f.r {
		low[i] = []rune(textfold.Fold(string(r)))[0]
	}
	var cr []rune
	var cidx []int
	for i, r := range low {
		if isAlnumRune(r) || (r > 0x7f && unicode.IsLetter(r)) {
			cr = append(cr, r)
			cidx = append(cidx, i)
		}
	}
	text, comp := string(low), string(cr)
	var out []hit
	br := byteRunes(text)
	bc := byteRunes(comp)
	for _, k := range kws {
		if k == "" {
			continue
		}
		for from := 0; ; {
			i := strings.Index(text[from:], k)
			if i < 0 {
				break
			}
			a := from + i
			out = append(out, hit{DetKeywords, br[a], br[a+len(k)]})
			from = a + len(k)
		}
		ck := compactKey(k)
		if len([]rune(ck)) >= 5 { // a short word would be found inside every long one
			for from := 0; ; {
				i := strings.Index(comp[from:], ck)
				if i < 0 {
					break
				}
				a := from + i
				ra, rb := bc[a], bc[a+len(ck)]
				out = append(out, hit{DetKeywords, cidx[ra], cidx[rb-1] + 1})
				from = a + len(ck)
			}
		}
	}
	return out
}

func compactKey(k string) string {
	var b strings.Builder
	for _, r := range k {
		if isAlnumRune(r) || (r > 0x7f && unicode.IsLetter(r)) {
			b.WriteRune(r)
		}
	}
	return b.String()
}

// NormalizeKeyword is the form a reserved word is stored and compared in.
func NormalizeKeyword(k string) string {
	return strings.TrimSpace(keyFold(strings.Join(strings.Fields(k), " ")))
}

// ---- masking ----

// mask replaces the ranges (original runes) of s with a marker. Overlaps are merged; a credential found by its shape is
// also passed through the secret redaction.
func mask(s string, hits []ohit) string {
	if len(hits) == 0 {
		return s
	}
	rs := []rune(s)
	sort.Slice(hits, func(i, j int) bool {
		if hits[i].a != hits[j].a {
			return hits[i].a < hits[j].a
		}
		return hits[i].b > hits[j].b
	})
	var b strings.Builder
	pos := 0
	secret := false
	for i := 0; i < len(hits); {
		h := hits[i]
		if h.whole && h.det == DetSecret {
			secret = true
			i++
			continue
		}
		end := h.b
		labels := []string{h.det}
		j := i + 1
		for ; j < len(hits) && hits[j].a < end; j++ {
			if hits[j].b > end {
				end = hits[j].b
			}
			if hits[j].det != h.det {
				labels = append(labels, hits[j].det)
			}
		}
		if h.a >= pos {
			b.WriteString(string(rs[pos:h.a]))
			pos = min(end, len(rs))
			if len(labels) > 1 {
				b.WriteString("[dato oculto]")
			} else {
				b.WriteString("[dato oculto: " + Label(h.det) + "]")
			}
		} else if end > pos {
			pos = min(end, len(rs))
		}
		i = j
	}
	if pos < len(rs) {
		b.WriteString(string(rs[pos:]))
	}
	out := b.String()
	if secret {
		out = sanitize.RedactSecrets(out, nil)
		if sanitize.RedactSecrets(fold(out).String(), nil) != fold(out).String() {
			out = "[dato oculto: clave o contraseña]"
		}
	}
	return out
}

// ---- policy ----

// Policy is what the rules that apply to one call say, per detector (the strictest action wins).
type Policy struct {
	Act      map[string]string   // detector -> block | mask
	RuleIDs  map[string][]string // detector -> the rules that decided it
	Keywords []string            // normalized reserved words
	kwAct    string
}

// Empty reports whether nothing is to be looked for.
func (p Policy) Empty() bool { return len(p.Act) == 0 && len(p.Keywords) == 0 }

func (p Policy) want() map[string]bool {
	w := map[string]bool{}
	for d := range p.Act {
		w[d] = true
	}
	return w
}

// Finding is what was found, never the value.
type Finding struct {
	Detector string   `json:"detector"`
	Action   string   `json:"action"` // block | mask
	RuleIDs  []string `json:"rule_ids"`
	Count    int      `json:"count"`
	Encoded  bool     `json:"encoded,omitempty"` // found after decoding
	Split    bool     `json:"split,omitempty"`   // found across several fields
	InKey    bool     `json:"in_key,omitempty"`
}

// Result of applying a policy to a payload.
type Result struct {
	Blocked   bool      `json:"blocked"`
	Masked    bool      `json:"masked"`
	Findings  []Finding `json:"findings"`
	Exhausted bool      `json:"-"` // the text was too complex to read in full: refused
}

type walker struct {
	p      Policy
	want   map[string]bool
	bud    *budget
	found  map[string]*Finding
	leaves []string
	masked bool
}

func (w *walker) note(det string, encoded, split, inKey bool) {
	act := w.p.Act[det]
	if det == DetKeywords {
		act = w.p.kwAct
	}
	if split || inKey {
		act = ActionBlock // a value spread over fields, or used as a name, cannot be masked in place
	}
	k := det + "|" + strconv.FormatBool(split) + strconv.FormatBool(inKey)
	f := w.found[k]
	if f == nil {
		ids := w.p.RuleIDs[det]
		f = &Finding{Detector: det, Action: act, RuleIDs: append([]string(nil), ids...), Split: split, InKey: inKey}
		w.found[k] = f
	}
	f.Count++
	f.Encoded = f.Encoded || encoded
	if act == ActionBlock {
		f.Action = ActionBlock
	}
}

func (w *walker) str(s string, inKey bool) string {
	if !inKey {
		w.leaves = append(w.leaves, s)
	}
	hs := scanString(s, w.want, w.p.Keywords, 0, w.bud)
	if len(hs) == 0 {
		return s
	}
	var toMask []ohit
	for _, h := range hs {
		w.note(h.det, h.encoded, false, inKey)
		act := w.p.Act[h.det]
		if h.det == DetKeywords {
			act = w.p.kwAct
		}
		if act == ActionMask && !inKey {
			toMask = append(toMask, h)
		}
	}
	if len(toMask) == 0 {
		return s
	}
	w.masked = true
	return mask(s, toMask)
}

func (w *walker) val(v any, depth int) any {
	if depth > 24 {
		w.str(fmt.Sprint(v), false)
		return v
	}
	switch x := v.(type) {
	case nil, bool:
		return v
	case string:
		return w.str(x, false)
	case float64:
		return w.num(v, strconv.FormatFloat(x, 'f', -1, 64))
	case float32:
		return w.num(v, strconv.FormatFloat(float64(x), 'f', -1, 32))
	case int:
		return w.num(v, strconv.Itoa(x))
	case int64:
		return w.num(v, strconv.FormatInt(x, 10))
	case fmt.Stringer:
		return w.num(v, x.String()) // json.Number
	case map[string]any:
		out := make(map[string]any, len(x))
		keys := make([]string, 0, len(x))
		for k := range x {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			w.str(k, true)
			out[k] = w.val(x[k], depth+1)
		}
		return out
	case []any:
		out := make([]any, len(x))
		for i, e := range x {
			out[i] = w.val(e, depth+1)
		}
		return out
	case []string:
		out := make([]string, len(x))
		for i, e := range x {
			out[i] = w.str(e, false)
		}
		return out
	case map[string]string:
		out := make(map[string]string, len(x))
		for k, e := range x {
			w.str(k, true)
			out[k] = w.str(e, false)
		}
		return out
	default:
		// a type nobody planned for: read as text, never let it through unseen
		w.str(fmt.Sprint(v), false)
		return v
	}
}

// num scans a number (a CLABE sent as an integer) and replaces it by the marker when it has to be masked.
func (w *walker) num(orig any, text string) any {
	s := w.str(text, false)
	if s != text {
		return s
	}
	return orig
}

// Apply scans the payload (a call's arguments, or what a connector answered) under the policy and returns a masked
// copy. The payload itself is never modified.
func Apply(p Policy, payload any) (any, Result) {
	var res Result
	if p.Empty() {
		return payload, res
	}
	w := &walker{p: p, want: p.want(), bud: &budget{}, found: map[string]*Finding{}}
	out := w.val(payload, 0)
	w.crossFields()
	res.Exhausted = w.bud.exhausted
	for _, f := range w.found {
		res.Findings = append(res.Findings, *f)
		if f.Action == ActionBlock {
			res.Blocked = true
		}
	}
	if res.Exhausted {
		res.Blocked = true
		res.Findings = append(res.Findings, Finding{Detector: "complex", Action: ActionBlock, Count: 1})
	}
	sort.Slice(res.Findings, func(i, j int) bool {
		if res.Findings[i].Detector != res.Findings[j].Detector {
			return res.Findings[i].Detector < res.Findings[j].Detector
		}
		return !res.Findings[i].Split
	})
	res.Masked = w.masked
	return out, res
}

// crossFields looks for an identifier the sender spread over several fields: the strings of the payload joined end to
// end are scanned, and only a finding that crosses the edge of one field counts.
func (w *walker) crossFields() {
	if len(w.leaves) < 2 {
		return
	}
	strict := map[string]bool{}
	for _, d := range []string{DetIBAN, DetCLABE, DetCard, DetCURP, DetDNI} {
		strict[d] = w.want[d]
	}
	var edges []int
	var b strings.Builder
	n := 0
	for _, l := range w.leaves {
		b.WriteString(l)
		n += utf8.RuneCountInString(l)
		edges = append(edges, n)
	}
	text := b.String()
	if utf8.RuneCountInString(text) > maxRunes {
		return
	}
	f := fold(text)
	// the fold may drop runes: compare in original runes
	for _, h := range direct(f.String(), strict) {
		a, bb := f.span(h.a, h.b)
		for _, e := range edges {
			if a < e && e < bb {
				w.note(h.det, false, true, false)
				break
			}
		}
	}
}
