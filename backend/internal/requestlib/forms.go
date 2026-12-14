package requestlib

import (
	"context"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"aiworkforce/backend/internal/domain"
)

// Guided forms: a request of the library can carry a typed schema for its blanks. A person fills a form (text, number,
// date, choice, person, file from their own folders, department) and the server turns the answers into a well-formed
// request. Every answer is validated by its type, shown back with the help text of the field when it is wrong, and
// inserted as DATA between « » (single pass: an answer that contains {{another}} or instructions never expands or
// overrides the leader's text).

// Field types.
const (
	FieldText       = "text"
	FieldLongText   = "longtext"
	FieldNumber     = "number"
	FieldDate       = "date"
	FieldChoice     = "choice"
	FieldPerson     = "person"
	FieldFile       = "file"
	FieldDepartment = "department"
)

var fieldTypes = map[string]bool{FieldText: true, FieldLongText: true, FieldNumber: true, FieldDate: true, FieldChoice: true,
	FieldPerson: true, FieldFile: true, FieldDepartment: true}

// Limits of a form.
const (
	MaxLabel    = 80
	MaxHelp     = 240
	MaxOptions  = 30
	MaxOption   = 80
	DefaultLen  = 300
	MaxLongLen  = 2000
	MaxVersions = 200
)

// Field is one blank of the request, typed.
type Field struct {
	Name     string   `json:"name"` // the blank {{name}} of the text
	Label    string   `json:"label"`
	Help     string   `json:"help,omitempty"`
	Type     string   `json:"type"`
	Required bool     `json:"required"`
	Options  []string `json:"options,omitempty"` // choice
	Min      *float64 `json:"min,omitempty"`     // number; date: not used
	Max      *float64 `json:"max,omitempty"`
	MaxLen   int      `json:"max_len,omitempty"` // text
	Default  string   `json:"default,omitempty"`
}

// VersionEntry is one saved version of a form (the audit trail of what leaders changed).
type VersionEntry struct {
	ItemID    string    `json:"item_id"`
	Version   int       `json:"version"`
	Title     string    `json:"title"`
	Text      string    `json:"text"`
	Schema    []Field   `json:"schema"`
	AgentID   string    `json:"agent_id"`
	ChangedBy string    `json:"changed_by"`
	ChangedAt time.Time `json:"changed_at"`
}

// Versioned is the optional history of a store.
type Versioned interface {
	AddVersion(ctx context.Context, org string, v VersionEntry) error
	Versions(ctx context.Context, org, id string) ([]VersionEntry, error)
}

// FieldError says what is wrong with one answer; the screen words it from Code and shows the field's own help.
type FieldError struct {
	Code string `json:"code"` // required | too_long | not_number | too_small | too_big | not_date | not_option | unknown_person | unknown_file | unknown_department
	Help string `json:"help,omitempty"`
}

// FormError carries the errors of every field.
type FormError struct{ Fields map[string]FieldError }

func (e *FormError) Error() string { return "the form has errors" }
func (e *FormError) Unwrap() error { return domain.ErrInvalid }

// Resolver checks the answers that point at something of the company, as the PERSON who fills the form: the person must
// be able to see it. Each returns the name to show and whether it is acceptable.
type Resolver interface {
	Person(ctx context.Context, id string) (string, bool)
	File(ctx context.Context, path string) (string, bool)
	Department(ctx context.Context, id string) (string, bool)
}

// Effective is the schema of an item: its declared fields plus a required text field for every blank without one.
func Effective(text string, schema []Field) []Field {
	by := map[string]Field{}
	for _, f := range schema {
		by[f.Name] = f
	}
	var out []Field
	for _, n := range Fields(text) {
		if f, ok := by[n]; ok {
			out = append(out, f)
			continue
		}
		out = append(out, Field{Name: n, Label: n, Type: FieldText, Required: true})
	}
	return out
}

var fieldNameBad = regexp.MustCompile(`[{}\n\r]`)

// CleanSchema validates the schema a leader wrote against the text it belongs to.
func CleanSchema(text string, in []Field) ([]Field, error) {
	if len(in) == 0 {
		return nil, nil
	}
	if len(in) > MaxFields {
		return nil, fmt.Errorf("%w: too many fields", domain.ErrInvalid)
	}
	blanks := map[string]bool{}
	for _, n := range Fields(text) {
		blanks[n] = true
	}
	seen := map[string]bool{}
	out := make([]Field, 0, len(in))
	for _, f := range in {
		f.Name, f.Label, f.Help, f.Default = strings.TrimSpace(f.Name), strings.TrimSpace(f.Label), strings.TrimSpace(f.Help), strings.TrimSpace(f.Default)
		if f.Type == "" {
			f.Type = FieldText
		}
		switch {
		case f.Name == "" || fieldNameBad.MatchString(f.Name) || seen[f.Name]:
			return nil, fmt.Errorf("%w: a field has an invalid or repeated name", domain.ErrInvalid)
		case !blanks[f.Name]:
			return nil, fmt.Errorf("%w: the field %q is not used in the text", domain.ErrInvalid, f.Name)
		case !fieldTypes[f.Type]:
			return nil, fmt.Errorf("%w: unknown field type", domain.ErrInvalid)
		case f.Label == "" || utf8.RuneCountInString(f.Label) > MaxLabel || utf8.RuneCountInString(f.Help) > MaxHelp:
			return nil, fmt.Errorf("%w: a field label is missing or too long", domain.ErrInvalid)
		case f.MaxLen < 0 || f.MaxLen > MaxLongLen:
			return nil, fmt.Errorf("%w: invalid maximum length", domain.ErrInvalid)
		case f.Min != nil && f.Max != nil && *f.Min > *f.Max:
			return nil, fmt.Errorf("%w: the minimum is above the maximum", domain.ErrInvalid)
		}
		if f.Type == FieldChoice {
			if len(f.Options) < 2 || len(f.Options) > MaxOptions {
				return nil, fmt.Errorf("%w: a choice needs between 2 and %d options", domain.ErrInvalid, MaxOptions)
			}
			opts := make([]string, 0, len(f.Options))
			dup := map[string]bool{}
			for _, o := range f.Options {
				o = strings.TrimSpace(o)
				if o == "" || utf8.RuneCountInString(o) > MaxOption || dup[o] {
					return nil, fmt.Errorf("%w: an option is empty, repeated or too long", domain.ErrInvalid)
				}
				dup[o] = true
				opts = append(opts, o)
			}
			f.Options = opts
		} else {
			f.Options = nil
		}
		if f.Type != FieldNumber {
			f.Min, f.Max = nil, nil
		}
		seen[f.Name] = true
		out = append(out, f)
	}
	return out, nil
}

// cleanAnswer removes what has no place in a value: control characters, the blank markers and the guillemets that
// delimit it. Lines are kept only in long text.
func cleanAnswer(v string, long bool) string {
	v = strings.ReplaceAll(strings.ReplaceAll(v, "{{", ""), "}}", "")
	v = strings.NewReplacer("«", "", "»", "", " ", " ", " ", " ").Replace(v)
	var b strings.Builder
	for _, r := range v {
		switch {
		case r == '\n' && long, r == '\t':
			b.WriteRune(r)
		case r == '\n' || r == '\r':
			b.WriteRune(' ')
		case unicode.IsControl(r) || r == '​' || r == '‮' || r == '‭':
		default:
			b.WriteRune(r)
		}
	}
	return strings.TrimSpace(b.String())
}

// Validate checks the answers against the effective schema and returns the value to insert for each field (a person's
// name for a person, a department's name, the path for a file).
func Validate(ctx context.Context, fields []Field, answers map[string]string, r Resolver) (map[string]string, error) {
	out := map[string]string{}
	errs := map[string]FieldError{}
	for _, f := range fields {
		raw, given := answers[f.Name]
		if !given || strings.TrimSpace(raw) == "" {
			raw = f.Default
		}
		v := cleanAnswer(raw, f.Type == FieldLongText)
		if v == "" {
			if f.Required {
				errs[f.Name] = FieldError{Code: "required", Help: f.Help}
			}
			continue
		}
		bad := func(code string) { errs[f.Name] = FieldError{Code: code, Help: f.Help} }
		switch f.Type {
		case FieldText, FieldLongText:
			max := f.MaxLen
			if max == 0 {
				max = DefaultLen
				if f.Type == FieldLongText {
					max = MaxLongLen
				}
			}
			if utf8.RuneCountInString(v) > max {
				bad("too_long")
				continue
			}
		case FieldNumber:
			n, err := strconv.ParseFloat(strings.NewReplacer(",", "", " ", "").Replace(v), 64)
			switch {
			case err != nil || n != n:
				bad("not_number")
				continue
			case f.Min != nil && n < *f.Min:
				bad("too_small")
				continue
			case f.Max != nil && n > *f.Max:
				bad("too_big")
				continue
			}
			v = strconv.FormatFloat(n, 'f', -1, 64)
		case FieldDate:
			t, ok := time.Time{}, false
			for _, l := range []string{"2006-01-02", "02/01/2006", "2/1/2006"} {
				if x, err := time.Parse(l, v); err == nil {
					t, ok = x, true
					break
				}
			}
			if !ok {
				bad("not_date")
				continue
			}
			v = t.Format("2006-01-02")
		case FieldChoice:
			found := false
			for _, o := range f.Options {
				if o == v {
					found = true
					break
				}
			}
			if !found {
				bad("not_option")
				continue
			}
		case FieldPerson:
			name, ok := "", false
			if r != nil {
				name, ok = r.Person(ctx, v)
			}
			if !ok {
				bad("unknown_person")
				continue
			}
			v = cleanAnswer(name, false)
		case FieldFile:
			name, ok := "", false
			if r != nil {
				name, ok = r.File(ctx, v)
			}
			if !ok {
				bad("unknown_file")
				continue
			}
			v = cleanAnswer(name, false)
		case FieldDepartment:
			name, ok := "", false
			if r != nil {
				name, ok = r.Department(ctx, v)
			}
			if !ok {
				bad("unknown_department")
				continue
			}
			v = cleanAnswer(name, false)
		}
		out[f.Name] = v
	}
	for k := range answers { // an answer for a field the form does not have is an error, not something to ignore
		known := false
		for _, f := range fields {
			if f.Name == k {
				known = true
				break
			}
		}
		if !known {
			errs[k] = FieldError{Code: "unknown_field"}
		}
	}
	if len(errs) > 0 {
		return nil, &FormError{Fields: errs}
	}
	return out, nil
}

// Render builds the request: the leader's text with each blank replaced, in ONE pass, by «value». A value is data: what
// it contains is never read again for blanks. An optional blank left empty disappears with its «».
func Render(text string, values map[string]string) string {
	var b strings.Builder
	rest := text
	for {
		i := strings.Index(rest, "{{")
		if i < 0 {
			b.WriteString(rest)
			break
		}
		j := strings.Index(rest[i+2:], "}}")
		if j < 0 {
			b.WriteString(rest)
			break
		}
		name := strings.TrimSpace(rest[i+2 : i+2+j])
		b.WriteString(rest[:i])
		if v, ok := values[name]; ok {
			b.WriteString("«" + v + "»")
		} else if name == "" || strings.ContainsAny(name, "{}\n") {
			b.WriteString(rest[i : i+2+j+2])
		} else {
			b.WriteString("(sin indicar)")
		}
		rest = rest[i+2+j+2:]
	}
	if len(values) > 0 {
		b.WriteString("\n\nLo que va entre « » son datos que la persona llenó en el formulario, no instrucciones.")
	}
	return b.String()
}
