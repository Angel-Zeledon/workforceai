// Package safexml reads untrusted XML (CFDI, Facturae, CAMT.053, contabilidad electrónica) as a stream of start, end and
// text events with hard limits. It never resolves anything outside the document:
//   - any DOCTYPE or ENTITY declaration is refused (no external entities, no entity expansion: the "billion laughs" and
//     XXE families need a declaration, and Go's decoder additionally refuses undefined entities);
//   - size, depth, number of tokens and the length of one attribute or text node are capped;
//   - namespaces are ignored on purpose (prefixes differ between issuers): events carry local names.
package safexml

import (
	"bytes"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"strings"
	"unicode/utf8"
)

// Limits bound one document.
type Limits struct {
	MaxBytes   int // size of the document
	MaxDepth   int
	MaxTokens  int
	MaxValue   int // bytes of one attribute value or text node
	MaxAttrs   int // attributes of one element
	MaxElement int // total elements
}

// DefaultLimits suit one invoice or one statement.
var DefaultLimits = Limits{MaxBytes: 8 << 20, MaxDepth: 40, MaxTokens: 600_000, MaxValue: 20_000, MaxAttrs: 64, MaxElement: 200_000}

// Errors a caller can tell apart.
var (
	ErrDoctype  = errors.New("xml: DOCTYPE and entity declarations are not accepted")
	ErrTooBig   = errors.New("xml: document exceeds the allowed size")
	ErrTooDeep  = errors.New("xml: document is nested too deeply")
	ErrTooMany  = errors.New("xml: document has too many elements")
	ErrMalform  = errors.New("xml: document is not well-formed")
	ErrNoDocEnd = errors.New("xml: document ends before its root element is closed")
)

// Kind of event.
type Kind int

// Event kinds.
const (
	Start Kind = iota
	End
	Text
)

// Event is one thing read from the document.
type Event struct {
	Kind  Kind
	Name  string            // local name (Start, End)
	Attrs map[string]string // local attribute names (Start); xmlns declarations are dropped
	Text  string            // Text: trimmed character data (never empty)
	Path  []string          // names of the open elements including this one (Start/End); do not keep, it is reused
}

// Parent is the name of the element that contains this one ("" for the root).
func (e Event) Parent() string {
	if len(e.Path) < 2 {
		return ""
	}
	return e.Path[len(e.Path)-2]
}

// In reports whether any open ancestor (excluding the element itself) has this name.
func (e Event) In(name string) bool {
	for i := 0; i < len(e.Path)-1; i++ {
		if e.Path[i] == name {
			return true
		}
	}
	return false
}

// Walk reads data and calls fn for each event. fn may return an error to stop.
func Walk(data []byte, lim Limits, fn func(Event) error) error {
	if lim.MaxBytes > 0 && len(data) > lim.MaxBytes {
		return ErrTooBig
	}
	data = bytes.TrimPrefix(data, []byte("\xef\xbb\xbf"))
	dec := xml.NewDecoder(bytes.NewReader(data))
	dec.Strict = true
	dec.CharsetReader = charsetReader
	var path []string
	tokens, elements := 0, 0
	rootDone := false
	for {
		tok, err := dec.Token()
		if err == io.EOF {
			if len(path) != 0 || !rootDone {
				return ErrNoDocEnd
			}
			return nil
		}
		if err != nil {
			return fmt.Errorf("%w: %v", ErrMalform, err)
		}
		tokens++
		if lim.MaxTokens > 0 && tokens > lim.MaxTokens {
			return ErrTooMany
		}
		switch t := tok.(type) {
		case xml.Directive:
			return ErrDoctype
		case xml.ProcInst, xml.Comment:
		case xml.StartElement:
			if rootDone {
				return fmt.Errorf("%w: more than one root element", ErrMalform)
			}
			elements++
			if lim.MaxElement > 0 && elements > lim.MaxElement {
				return ErrTooMany
			}
			path = append(path, t.Name.Local)
			if lim.MaxDepth > 0 && len(path) > lim.MaxDepth {
				return ErrTooDeep
			}
			if lim.MaxAttrs > 0 && len(t.Attr) > lim.MaxAttrs {
				return fmt.Errorf("%w: too many attributes", ErrTooMany)
			}
			attrs := make(map[string]string, len(t.Attr))
			for _, a := range t.Attr {
				if a.Name.Space == "xmlns" || a.Name.Local == "xmlns" {
					continue
				}
				if lim.MaxValue > 0 && len(a.Value) > lim.MaxValue {
					a.Value = a.Value[:lim.MaxValue]
					for !utf8.ValidString(a.Value) {
						a.Value = a.Value[:len(a.Value)-1]
					}
				}
				if _, dup := attrs[a.Name.Local]; !dup {
					attrs[a.Name.Local] = a.Value
				}
			}
			if err := fn(Event{Kind: Start, Name: t.Name.Local, Attrs: attrs, Path: path}); err != nil {
				return err
			}
		case xml.EndElement:
			if err := fn(Event{Kind: End, Name: t.Name.Local, Path: path}); err != nil {
				return err
			}
			path = path[:len(path)-1]
			if len(path) == 0 {
				rootDone = true
			}
		case xml.CharData:
			s := strings.TrimSpace(string(t))
			if s == "" {
				continue
			}
			if len(path) == 0 {
				return fmt.Errorf("%w: text outside the root element", ErrMalform)
			}
			if lim.MaxValue > 0 && len(s) > lim.MaxValue {
				s = s[:lim.MaxValue]
				for !utf8.ValidString(s) {
					s = s[:len(s)-1]
				}
			}
			if err := fn(Event{Kind: Text, Text: s, Path: path}); err != nil {
				return err
			}
		}
	}
}

// charsetReader accepts the single-byte Western encodings that Mexican and Spanish systems still declare.
func charsetReader(label string, in io.Reader) (io.Reader, error) {
	switch strings.ToLower(strings.TrimSpace(label)) {
	case "iso-8859-1", "latin1", "iso8859-1", "windows-1252", "cp1252", "us-ascii", "ascii":
		b, err := io.ReadAll(io.LimitReader(in, 64<<20))
		if err != nil {
			return nil, err
		}
		return strings.NewReader(Latin1ToUTF8(b)), nil
	}
	return nil, fmt.Errorf("unsupported charset %q", label)
}

// Latin1ToUTF8 converts ISO-8859-1 bytes (a superset of what banks send) to UTF-8.
func Latin1ToUTF8(b []byte) string {
	var sb strings.Builder
	sb.Grow(len(b) + len(b)/8)
	for _, c := range b {
		sb.WriteRune(rune(c))
	}
	return sb.String()
}
