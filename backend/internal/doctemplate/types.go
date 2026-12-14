// Package doctemplate is «Mi plantilla»: a department (or a person) uploads the model file it already uses (its Excel
// reconciliation, its offer letter in Word...) and the deliverables of that kind come out IN that file: a copy of the
// template, filled in, with its formulas, styles, headers and numbering untouched. This package is the pure part: it
// reads a template and learns its structure (Analyze), suggests how its columns and fields are named (SuggestMapping),
// and fills a copy of it (Fill) giving back the bytes and a validation report in Spanish. Nothing here touches the
// network, a database or the file system; the registry that stores templates, versions and permissions is service.go.
//
// Safety, in this order: a file with macros (.xlsm, .docm, a vbaProject inside a file that says it has none), a
// password-protected one, one that links an external template, or an oversized or bomb-like package is refused when it
// is uploaded; what is written into a cell never starts a formula (sanitizeText); a formula of the template is never
// replaced unless the confirmed mapping says so, and then the report says it.
package doctemplate

import (
	"errors"
	"fmt"
	"strings"
)

// Formats a template can have. PowerPoint is registered by whoever implements it (RegisterFormat).
const (
	FormatXLSX = "xlsx"
	FormatDOCX = "docx"
	FormatPPTX = "pptx"
)

// Limits keep one template and one filled deliverable bounded.
const (
	MaxTemplateBytes = 10 << 20
	MaxFillRows      = 20000  // rows one fill writes into a sheet
	MaxFillCells     = 200000 // cells one fill writes
	MaxScanRows      = 300000 // rows read to learn a sheet (a bigger one is analysed up to here, and says so)
	MaxFieldRunes    = 4000   // one value
	MaxFields        = 200    // fields of one template
	headerScanRows   = 30     // the header row is looked for in the first rows
)

// ErrRefused is a template (or a fill) the system will not touch; the message is already readable (Spanish).
type ErrRefused struct{ Msg string }

func (e *ErrRefused) Error() string { return e.Msg }

func refuse(format string, a ...any) error { return &ErrRefused{Msg: fmt.Sprintf(format, a...)} }

// IsRefused reports whether err is a refusal with a readable message.
func IsRefused(err error) bool { var r *ErrRefused; return errors.As(err, &r) }

// Analysis is what the system learned of a template.
type Analysis struct {
	Format   string      `json:"format"`
	Sheets   []SheetInfo `json:"sheets,omitempty"` // xlsx
	Docx     *DocxInfo   `json:"docx,omitempty"`   // docx
	Warnings []string    `json:"warnings,omitempty"`
}

// SheetInfo is one worksheet of an Excel template.
type SheetInfo struct {
	Name         string       `json:"name"`
	Hidden       bool         `json:"hidden,omitempty"`
	Protected    bool         `json:"protected,omitempty"`
	Rows         int          `json:"rows"` // last used row
	Merged       []string     `json:"merged,omitempty"`
	HeaderRow    int          `json:"header_row"` // 0 = no table found
	FirstDataRow int          `json:"first_data_row,omitempty"`
	LastDataRow  int          `json:"last_data_row,omitempty"`
	TotalRow     int          `json:"total_row,omitempty"` // a row of totals under the data, 0 = none
	Columns      []ColumnInfo `json:"columns,omitempty"`
	Formulas     int          `json:"formulas"`        // cells with a formula
	Cells        []CellGuess  `json:"cells,omitempty"` // single cells that look like fields (a label, {{field}}, a defined name)
	Truncated    bool         `json:"truncated,omitempty"`
}

// CellGuess is a single cell that probably holds one field: a label with an empty cell next to it, a {{field}} text,
// or a cell with a defined name.
type CellGuess struct {
	Cell   string `json:"cell"`
	Label  string `json:"label"`
	Source string `json:"source"` // label | placeholder | name
	Field  string `json:"field"`
}

// ColumnInfo is one column of the table of a sheet.
type ColumnInfo struct {
	Col     string `json:"col"` // letter
	Header  string `json:"header"`
	Kind    string `json:"kind"` // text | number | currency | percent | date | formula
	Formula string `json:"formula,omitempty"`
}

// DocxInfo is what a Word template has.
type DocxInfo struct {
	Placeholders []string `json:"placeholders,omitempty"` // {{name}} anywhere (body, headers, footers, text boxes)
	TableFields  []string `json:"table_fields,omitempty"` // {{table.column}} in a table row (the row repeats)
	Controls     []string `json:"controls,omitempty"`     // content controls (tag or title)
	Bookmarks    []string `json:"bookmarks,omitempty"`    // bookmarks that are not Word's own
	Styles       []string `json:"styles,omitempty"`       // paragraph styles used
	Headers      int      `json:"headers"`                // header parts
	Footers      int      `json:"footers"`                // footer parts
	Tables       int      `json:"tables"`
	Numbered     bool     `json:"numbered,omitempty"` // the document uses automatic numbering
	Images       int      `json:"images"`
}

// Mapping is what the person confirms: which cell or column means which field.
type Mapping struct {
	Sheets []SheetMap `json:"sheets,omitempty"` // xlsx: tables
	Cells  []CellMap  `json:"cells,omitempty"`  // xlsx: single cells (a customer name, a date)
	Fields []FieldMap `json:"fields,omitempty"` // docx: placeholders, controls, bookmarks, table fields
}

// SheetMap maps the columns of one table.
type SheetMap struct {
	Sheet        string   `json:"sheet"`
	HeaderRow    int      `json:"header_row"`
	FirstDataRow int      `json:"first_data_row"`
	LastDataRow  int      `json:"last_data_row"`
	TotalRow     int      `json:"total_row,omitempty"`
	Table        string   `json:"table"` // the name the agent uses for the rows of this table
	Columns      []ColMap `json:"columns"`
}

// ColMap maps one column to a field.
type ColMap struct {
	Col      string `json:"col"`
	Header   string `json:"header"`
	Field    string `json:"field,omitempty"` // empty = the column is not filled (a formula column, a note)
	Type     string `json:"type"`            // text | number | currency | percent | date
	Required bool   `json:"required,omitempty"`
	// Overwrite allows replacing a formula the template has in this column (the report says it).
	Overwrite bool `json:"overwrite_formula,omitempty"`
}

// CellMap maps one cell to a field.
type CellMap struct {
	Sheet     string `json:"sheet"`
	Cell      string `json:"cell"`
	Field     string `json:"field"`
	Type      string `json:"type"`
	Required  bool   `json:"required,omitempty"`
	Overwrite bool   `json:"overwrite_formula,omitempty"`
}

// FieldMap maps a Word field.
type FieldMap struct {
	Name     string `json:"name"`
	Kind     string `json:"kind"` // placeholder | control | bookmark | table
	Type     string `json:"type"` // text | number | date | money
	Required bool   `json:"required"`
	Label    string `json:"label,omitempty"`
}

// FillInput is what goes into the template. Values are single fields; Tables are rows by table name.
type FillInput struct {
	Values map[string]any              `json:"values,omitempty"`
	Tables map[string][]map[string]any `json:"tables,omitempty"`
}

// Report levels.
const (
	LevelError = "error" // the deliverable is not right: it is not saved
	LevelWarn  = "warn"  // saved; a person should look
	LevelInfo  = "info"
)

// Item is one line of the validation report.
type Item struct {
	Level string `json:"level"`
	Code  string `json:"code"`
	// Key names the exact message (a code can have several wordings); with Args (the values that go into it, in order) the
	// screens write the line in the person's language. Message is the Spanish sentence, for agents and the audit.
	Key     string   `json:"key,omitempty"`
	Args    []string `json:"args,omitempty"`
	Where   string   `json:"where,omitempty"`
	Message string   `json:"message"` // Spanish, readable
}

func argStrings(a []any) []string {
	if len(a) == 0 {
		return nil
	}
	out := make([]string, len(a))
	for i, v := range a {
		out[i] = fmt.Sprint(v)
	}
	return out
}

// Report is the validation of one fill.
type Report struct {
	Items []Item `json:"items"`
}

func (r *Report) add(level, code, key, where, format string, a ...any) {
	if len(r.Items) >= 200 {
		return
	}
	r.Items = append(r.Items, Item{Level: level, Code: code, Key: key, Args: argStrings(a), Where: where, Message: fmt.Sprintf(format, a...)})
}

// Errors counts the errors of the report; a fill with errors is not a deliverable.
func (r Report) Errors() int { return r.count(LevelError) }

// Warnings counts the warnings.
func (r Report) Warnings() int { return r.count(LevelWarn) }

func (r Report) count(level string) int {
	n := 0
	for _, it := range r.Items {
		if it.Level == level {
			n++
		}
	}
	return n
}

// Summary is the report in a few lines of text (for the agent and the approval card).
func (r Report) Summary() string {
	if len(r.Items) == 0 {
		return "sin observaciones"
	}
	var b strings.Builder
	for i, it := range r.Items {
		if i >= 12 {
			fmt.Fprintf(&b, "\n... y %d más", len(r.Items)-i)
			break
		}
		if i > 0 {
			b.WriteString("\n")
		}
		fmt.Fprintf(&b, "- [%s] %s", it.Level, it.Message)
	}
	return b.String()
}

// Handler is a format of template. xlsx and docx are built in; PowerPoint registers its own.
type Handler struct {
	Analyze func(data []byte) (Analysis, error)
	Suggest func(a Analysis) Mapping
	Fill    func(data []byte, m Mapping, in FillInput) ([]byte, Report, error)
	Ext     string // ".xlsx"
}

var handlers = map[string]Handler{}

// RegisterFormat adds a format (pptx). It is meant to be called from an init().
func RegisterFormat(format string, h Handler) { handlers[format] = h }

// FormatOfName returns the template format of a file name ("" = not a supported template).
func FormatOfName(name string) string {
	n := strings.ToLower(name)
	for f, h := range handlers {
		if strings.HasSuffix(n, h.Ext) {
			return f
		}
	}
	return ""
}

// Analyze reads a template. A file that cannot be a safe template is refused with a readable message.
func Analyze(name string, data []byte) (Analysis, error) {
	n := strings.ToLower(name)
	for _, ext := range []string{".xlsm", ".xlsb", ".xltm", ".docm", ".dotm", ".pptm", ".potm"} {
		if strings.HasSuffix(n, ext) {
			return Analysis{}, refuse("El archivo tiene macros (%s). Por seguridad no se aceptan: guárdalo sin macros (.xlsx o .docx) y súbelo otra vez.", ext)
		}
	}
	f := FormatOfName(name)
	if f == "" {
		return Analysis{}, refuse("Este tipo de archivo no sirve como plantilla. Sube un Excel (.xlsx) o un Word (.docx).")
	}
	if len(data) == 0 {
		return Analysis{}, refuse("El archivo está vacío.")
	}
	if len(data) > MaxTemplateBytes {
		return Analysis{}, refuse("El archivo pesa más de %d MB: usa una versión más ligera de la plantilla.", MaxTemplateBytes>>20)
	}
	if err := checkPackage(data); err != nil {
		return Analysis{}, err
	}
	return handlers[f].Analyze(data)
}

// SuggestMapping proposes names for the columns and fields of an analysed template; the person confirms or edits it.
func SuggestMapping(a Analysis) Mapping {
	if h, ok := handlers[a.Format]; ok && h.Suggest != nil {
		return h.Suggest(a)
	}
	return Mapping{}
}

// Fill writes the input into a copy of the template. It returns the bytes and the report; a report with errors means
// the bytes must not be delivered as they are.
func Fill(format string, data []byte, m Mapping, in FillInput) ([]byte, Report, error) {
	h, ok := handlers[format]
	if !ok {
		return nil, Report{}, refuse("Este formato de plantilla todavía no está disponible.")
	}
	if err := checkPackage(data); err != nil {
		return nil, Report{}, err
	}
	return h.Fill(data, m, in)
}

func init() {
	RegisterFormat(FormatXLSX, Handler{Analyze: analyzeXLSX, Suggest: suggestXLSX, Fill: fillXLSX, Ext: ".xlsx"})
	RegisterFormat(FormatDOCX, Handler{Analyze: analyzeDOCX, Suggest: suggestDOCX, Fill: fillDOCX, Ext: ".docx"})
}
