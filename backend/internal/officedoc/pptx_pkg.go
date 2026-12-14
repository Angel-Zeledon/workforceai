package officedoc

import (
	"archive/zip"
	"bytes"
	"io"
	"path"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

// An OOXML package held in memory, with just the plumbing PowerPoint files need:
// parts, [Content_Types].xml, relationships and the slide list. Everything the
// code does not touch is copied byte for byte (theme, master, layouts, media).

const (
	maxPkgEntries = 5000
	maxPkgPart    = 32 << 20
	maxPkgTotal   = 96 << 20
	maxPkgInput   = 40 << 20

	relNS    = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
	ctSlide  = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
	ctNotes  = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
	ctNotesM = "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"
	ctChart  = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
	ctTheme  = "application/vnd.openxmlformats-officedocument.theme+xml"
	ctPres   = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
)

// CodeMacros is the stable code of a refused macro-enabled file.
const CodeMacros = "macros_not_allowed"

type pkg struct {
	order []string
	parts map[string][]byte
}

// pkgErr is a refusal while reading a package.
type pkgErr struct{ code, msg string }

func (e *pkgErr) Error() string { return e.code + ": " + e.msg }

func newPkg() *pkg { return &pkg{parts: map[string][]byte{}} }

func (p *pkg) has(name string) bool { _, ok := p.parts[name]; return ok }

func (p *pkg) set(name string, b []byte) {
	if _, ok := p.parts[name]; !ok {
		p.order = append(p.order, name)
	}
	p.parts[name] = b
}

func (p *pkg) del(name string) {
	if _, ok := p.parts[name]; !ok {
		return
	}
	delete(p.parts, name)
	for i, n := range p.order {
		if n == name {
			p.order = append(p.order[:i], p.order[i+1:]...)
			break
		}
	}
}

func safePartName(n string) bool {
	return n != "" && !strings.HasPrefix(n, "/") && !strings.Contains(n, "\\") && !strings.Contains(n, "..")
}

// readPkg opens a zip with every bound the document editors use. It refuses macro packages.
func readPkg(data []byte) (*pkg, *pkgErr) {
	if len(data) > maxPkgInput {
		return nil, &pkgErr{CodeTooLarge, "the file is too large to read safely"}
	}
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil || len(zr.File) > maxPkgEntries {
		return nil, &pkgErr{CodeUnsupported, "the file could not be read safely"}
	}
	var total uint64
	for _, f := range zr.File {
		total += f.UncompressedSize64
		if f.UncompressedSize64 > maxPkgPart {
			return nil, &pkgErr{CodeTooLarge, "the file is too large to read safely"}
		}
	}
	if total > maxPkgTotal {
		return nil, &pkgErr{CodeTooLarge, "the file is too large to read safely"}
	}
	p := newPkg()
	for _, f := range zr.File {
		if strings.HasSuffix(f.Name, "/") {
			continue
		}
		if !safePartName(f.Name) {
			return nil, &pkgErr{CodeUnsupported, "the file has an unsafe part name"}
		}
		if p.has(f.Name) {
			return nil, &pkgErr{CodeUnsupported, "the file repeats a part"}
		}
		rc, err := f.Open()
		if err != nil {
			return nil, &pkgErr{CodeUnsupported, "the file could not be read safely"}
		}
		b, err := io.ReadAll(io.LimitReader(rc, maxPkgPart+1))
		rc.Close()
		if err != nil || len(b) > maxPkgPart {
			return nil, &pkgErr{CodeUnsupported, "the file could not be read safely"}
		}
		p.set(f.Name, b)
	}
	ct, ok := p.parts["[Content_Types].xml"]
	if !ok {
		return nil, &pkgErr{CodeUnsupported, "this is not an Office file ([Content_Types].xml is missing)"}
	}
	if isMacroPkg(p, string(ct)) {
		return nil, &pkgErr{CodeMacros, "files with macros (.pptm, .potm, .docm) are not accepted"}
	}
	return p, nil
}

func isMacroPkg(p *pkg, ct string) bool {
	if strings.Contains(ct, "macroEnabled") || strings.Contains(ct, "vbaProject") {
		return true
	}
	for n := range p.parts {
		l := strings.ToLower(n)
		if strings.HasSuffix(l, "vbaproject.bin") || strings.HasSuffix(l, "vbadata.xml") {
			return true
		}
	}
	return false
}

// HasMacros reports whether the bytes are an Office package that carries macros.
func HasMacros(data []byte) bool {
	_, err := readPkg(data)
	return err != nil && err.code == CodeMacros
}

func (p *pkg) bytes() ([]byte, error) {
	var out bytes.Buffer
	zw := zip.NewWriter(&out)
	names := append([]string(nil), p.order...)
	// [Content_Types].xml first, as Office writes it
	sort.SliceStable(names, func(i, j int) bool { return names[i] == "[Content_Types].xml" && names[j] != "[Content_Types].xml" })
	for _, n := range names {
		w, err := zw.CreateHeader(&zip.FileHeader{Name: n, Method: zip.Deflate})
		if err != nil {
			return nil, err
		}
		if _, err := w.Write(p.parts[n]); err != nil {
			return nil, err
		}
	}
	if err := zw.Close(); err != nil {
		return nil, err
	}
	return out.Bytes(), nil
}

// ---- content types ----

func (p *pkg) addOverride(part, ct string) {
	s := string(p.parts["[Content_Types].xml"])
	tag := `<Override PartName="/` + part + `" ContentType="` + ct + `"/>`
	if strings.Contains(s, `PartName="/`+part+`"`) {
		re := regexp.MustCompile(`<Override PartName="/` + regexp.QuoteMeta(part) + `"[^>]*/>`)
		s = re.ReplaceAllLiteralString(s, tag)
	} else {
		s = strings.Replace(s, "</Types>", tag+"</Types>", 1)
	}
	p.parts["[Content_Types].xml"] = []byte(s)
}

func (p *pkg) addDefault(ext, ct string) {
	s := string(p.parts["[Content_Types].xml"])
	if regexp.MustCompile(`(?i)<Default Extension="` + regexp.QuoteMeta(ext) + `"`).MatchString(s) {
		return
	}
	s = strings.Replace(s, "</Types>", `<Default Extension="`+ext+`" ContentType="`+ct+`"/></Types>`, 1)
	p.parts["[Content_Types].xml"] = []byte(s)
}

func (p *pkg) dropOverride(part string) {
	s := string(p.parts["[Content_Types].xml"])
	re := regexp.MustCompile(`<Override PartName="/` + regexp.QuoteMeta(part) + `"[^>]*/>`)
	p.parts["[Content_Types].xml"] = []byte(re.ReplaceAllString(s, ""))
}

// ---- relationships ----

type rel struct{ id, typ, target, mode string }

var (
	reRel     = regexp.MustCompile(`<Relationship\s[^>]*?/>`)
	reAttrID  = regexp.MustCompile(`\sId="([^"]*)"`)
	reAttrTyp = regexp.MustCompile(`\sType="([^"]*)"`)
	reAttrTgt = regexp.MustCompile(`\sTarget="([^"]*)"`)
	reAttrMod = regexp.MustCompile(`\sTargetMode="([^"]*)"`)
)

func relsName(part string) string {
	if d := path.Dir(part); d != "." {
		return d + "/_rels/" + path.Base(part) + ".rels"
	}
	return "_rels/" + path.Base(part) + ".rels"
}

func attr(re *regexp.Regexp, s string) string {
	if m := re.FindStringSubmatch(s); m != nil {
		return unesc(m[1])
	}
	return ""
}

func unesc(s string) string {
	return strings.NewReplacer("&amp;", "&", "&lt;", "<", "&gt;", ">", "&quot;", `"`, "&apos;", "'").Replace(s)
}

func (p *pkg) rels(part string) []rel {
	b, ok := p.parts[relsName(part)]
	if !ok {
		return nil
	}
	var out []rel
	for _, m := range reRel.FindAllString(string(b), -1) {
		out = append(out, rel{id: attr(reAttrID, m), typ: attr(reAttrTyp, m), target: attr(reAttrTgt, m), mode: attr(reAttrMod, m)})
	}
	return out
}

func (p *pkg) writeRels(part string, rs []rel) {
	var b strings.Builder
	b.WriteString(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">`)
	for _, r := range rs {
		b.WriteString(`<Relationship Id="` + esc(r.id) + `" Type="` + esc(r.typ) + `" Target="` + esc(r.target) + `"`)
		if r.mode != "" {
			b.WriteString(` TargetMode="` + esc(r.mode) + `"`)
		}
		b.WriteString(`/>`)
	}
	b.WriteString(`</Relationships>`)
	p.set(relsName(part), []byte(b.String()))
}

// addRel appends a relationship from part to target (a package path) and returns its id.
func (p *pkg) addRel(part, typ, targetPart string) string {
	rs := p.rels(part)
	used := map[string]bool{}
	for _, r := range rs {
		used[r.id] = true
	}
	id := ""
	for i := 1; ; i++ {
		if id = "rId" + strconv.Itoa(i); !used[id] {
			break
		}
	}
	rs = append(rs, rel{id: id, typ: typ, target: relTarget(part, targetPart)})
	p.writeRels(part, rs)
	return id
}

func relTarget(from, to string) string {
	var fd, td []string
	if d := path.Dir(from); d != "." {
		fd = strings.Split(d, "/")
	}
	if d := path.Dir(to); d != "." {
		td = strings.Split(d, "/")
	}
	i := 0
	for i < len(fd) && i < len(td) && fd[i] == td[i] {
		i++
	}
	var segs []string
	for k := i; k < len(fd); k++ {
		segs = append(segs, "..")
	}
	segs = append(segs, td[i:]...)
	segs = append(segs, path.Base(to))
	return strings.Join(segs, "/")
}

// resolve turns a relationship target of part into a package path.
func resolvePart(part, target string) string {
	if strings.HasPrefix(target, "/") {
		return strings.TrimPrefix(target, "/")
	}
	return path.Clean(path.Join(path.Dir(part), target))
}

func (p *pkg) relOfType(part, suffix string) (rel, bool) {
	for _, r := range p.rels(part) {
		if strings.HasSuffix(r.typ, "/"+suffix) {
			return r, true
		}
	}
	return rel{}, false
}

// nextName finds the first free "dir/prefixN.ext".
func (p *pkg) nextName(dir, prefix, ext string) string {
	for i := 1; ; i++ {
		n := dir + "/" + prefix + strconv.Itoa(i) + ext
		if !p.has(n) {
			return n
		}
	}
}

// ownerOfRels is the part a .rels file belongs to.
func ownerOfRels(name string) string {
	if strings.HasPrefix(name, "_rels/") {
		return strings.TrimSuffix(strings.TrimPrefix(name, "_rels/"), ".rels")
	}
	return strings.TrimSuffix(strings.Replace(name, "/_rels/", "/", 1), ".rels")
}

// referrers counts the relationships (outside the skipped owners) that point at target.
func (p *pkg) referrers(target string, skip map[string]bool) int {
	n := 0
	for name := range p.parts {
		if !strings.HasSuffix(name, ".rels") {
			continue
		}
		owner := ownerOfRels(name)
		if skip[owner] {
			continue
		}
		for _, r := range p.rels(owner) {
			if r.mode != "External" && resolvePart(owner, r.target) == target {
				n++
			}
		}
	}
	return n
}
