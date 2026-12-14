package doctemplate

import (
	"archive/zip"
	"bytes"
	"fmt"
	"io"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"
)

const (
	maxEntries   = 5000
	maxPartBytes = 64 << 20
	maxTotal     = 200 << 20
)

// checkPackage refuses what must never become a template: not an Office package (an old binary file, a file with a
// password, which Office stores as an OLE container), a package with macros or ActiveX, one that links an external
// template (Word loads it when the file opens), and one whose parts are bomb-like.
func checkPackage(data []byte) error {
	if bytes.HasPrefix(data, []byte{0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1}) {
		return refuse("El archivo está protegido con contraseña o es de un formato antiguo. Quita la contraseña, guárdalo como .xlsx o .docx y súbelo otra vez.")
	}
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return refuse("No se pudo abrir el archivo: parece dañado o no es un documento de Office.")
	}
	if len(zr.File) > maxEntries {
		return refuse("El archivo tiene demasiadas partes internas para ser una plantilla.")
	}
	var total uint64
	for _, f := range zr.File {
		total += f.UncompressedSize64
		if f.UncompressedSize64 > maxPartBytes || total > maxTotal {
			return refuse("El archivo es demasiado grande por dentro para ser una plantilla.")
		}
		// a part that expands a thousandfold is a bomb, not a document
		if f.CompressedSize64 > 0 && f.UncompressedSize64/f.CompressedSize64 > 2000 && f.UncompressedSize64 > 1<<20 {
			return refuse("El archivo no parece un documento normal y no se puede usar como plantilla.")
		}
		n := strings.ToLower(f.Name)
		switch {
		case strings.Contains(n, "vbaproject") || strings.HasSuffix(n, ".bin") && strings.Contains(n, "vba"):
			return refuse("El archivo contiene macros. Por seguridad no se aceptan: guárdalo sin macros y súbelo otra vez.")
		case strings.HasPrefix(n, "xl/activex/") || strings.HasPrefix(n, "word/activex/") || strings.Contains(n, "/activex/"):
			return refuse("El archivo contiene controles ActiveX. Por seguridad no se aceptan: quítalos y súbelo otra vez.")
		case strings.HasPrefix(n, "xl/macrosheets/") || strings.HasPrefix(n, "xl/dialogsheets/"):
			return refuse("El archivo contiene hojas de macros antiguas. Por seguridad no se aceptan.")
		}
		if f.Name == "[Content_Types].xml" {
			b, err := readPart(f)
			if err != nil {
				return refuse("No se pudo leer el archivo de forma segura.")
			}
			if bytes.Contains(bytes.ToLower(b), []byte("macroenabled")) || bytes.Contains(bytes.ToLower(b), []byte("vbaproject")) {
				return refuse("El archivo tiene macros activadas. Por seguridad no se aceptan: guárdalo como .xlsx o .docx sin macros.")
			}
		}
		if strings.HasSuffix(n, ".rels") {
			b, err := readPart(f)
			if err != nil {
				return refuse("No se pudo leer el archivo de forma segura.")
			}
			low := bytes.ToLower(b)
			if bytes.Contains(low, []byte("attachedtemplate")) && bytes.Contains(low, []byte(`targetmode="external"`)) {
				return refuse("El documento está ligado a una plantilla externa. Por seguridad no se acepta: quita el vínculo (Archivo, Opciones, Complementos) y súbelo otra vez.")
			}
		}
	}
	return nil
}

func readPart(f *zip.File) ([]byte, error) {
	rc, err := f.Open()
	if err != nil {
		return nil, err
	}
	defer rc.Close()
	return io.ReadAll(io.LimitReader(rc, maxPartBytes+1))
}

// dangerousLead are the characters with which a spreadsheet reads a text as a formula (also after a tab or a carriage
// return, and their full-width forms).
func dangerousLead(r rune) bool {
	switch r {
	case '=', '+', '-', '@', '\t', '\r', '＝', '＋', '－', '＠':
		return true
	}
	return false
}

// sanitizeText cleans a value that goes into a document: no control characters, bounded, and a text that would start a
// formula in a spreadsheet gets a quote in front so it stays text. changed tells the caller it was protected.
func sanitizeText(s string) (out string, protected bool) {
	var b strings.Builder
	for _, r := range s {
		switch {
		case r == '\n' || r == '\t':
			b.WriteRune(r)
		case r == '\r':
			b.WriteRune('\n')
		case unicode.IsControl(r), r == 0x2028, r == 0x2029, r == 0xFEFF, r == 0x200B:
			// dropped
		default:
			b.WriteRune(r)
		}
	}
	out = b.String()
	if utf8.RuneCountInString(out) > MaxFieldRunes {
		out = string([]rune(out)[:MaxFieldRunes])
	}
	trimmed := strings.TrimLeftFunc(out, func(r rune) bool { return r == ' ' || r == ' ' })
	if trimmed != "" {
		if r, _ := utf8.DecodeRuneInString(trimmed); dangerousLead(r) {
			return "'" + out, true
		}
	}
	return out, false
}

var nonSlug = regexp.MustCompile(`[^a-z0-9]+`)

// slug turns a header into a field name: «Importe neto (MXN)» -> importe_neto_mxn.
func slug(s string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(strings.TrimSpace(s)) {
		switch r {
		case 'á', 'à', 'ä', 'â':
			r = 'a'
		case 'é', 'è', 'ë', 'ê':
			r = 'e'
		case 'í', 'ì', 'ï', 'î':
			r = 'i'
		case 'ó', 'ò', 'ö', 'ô':
			r = 'o'
		case 'ú', 'ù', 'ü', 'û':
			r = 'u'
		case 'ñ':
			r = 'n'
		}
		b.WriteRune(r)
	}
	out := strings.Trim(nonSlug.ReplaceAllString(b.String(), "_"), "_")
	if len(out) > 40 {
		out = strings.Trim(out[:40], "_")
	}
	return out
}

var (
	reUS = regexp.MustCompile(`^-?\d{1,3}(,\d{3})+(\.\d+)?$`)
	reES = regexp.MustCompile(`^-?\d{1,3}(\.\d{3})+(,\d+)?$`)
)

// parseNumber reads a number the way people write it: 1234.5, "1,234.50", "1.234,50", "$ 1,200", "12%".
func parseNumber(v any) (float64, bool) {
	switch x := v.(type) {
	case float64:
		return x, true
	case float32:
		return float64(x), true
	case int:
		return float64(x), true
	case int64:
		return float64(x), true
	case string:
		s := strings.TrimSpace(x)
		s = strings.TrimLeft(s, "$€£ ")
		pct := strings.HasSuffix(s, "%")
		s = strings.TrimSpace(strings.TrimSuffix(s, "%"))
		switch {
		case reUS.MatchString(s):
			s = strings.ReplaceAll(s, ",", "")
		case reES.MatchString(s):
			s = strings.ReplaceAll(strings.ReplaceAll(s, ".", ""), ",", ".")
		case strings.Count(s, ",") == 1 && !strings.Contains(s, "."):
			s = strings.Replace(s, ",", ".", 1) // 12,5
		}
		f, err := strconv.ParseFloat(s, 64)
		if err != nil || f != f || f > 1e15 || f < -1e15 {
			return 0, false
		}
		if pct {
			f /= 100
		}
		return f, true
	}
	return 0, false
}

var dateLayouts = []string{"2006-01-02", "2006-01-02T15:04:05Z07:00", "02/01/2006", "2/1/2006", "02-01-2006", "2006/01/02"}

// parseDate reads a date as ISO (2026-12-31) or the Spanish day/month/year.
func parseDate(v any) (time.Time, bool) {
	if t, ok := v.(time.Time); ok {
		return t, true
	}
	s, ok := v.(string)
	if !ok {
		return time.Time{}, false
	}
	s = strings.TrimSpace(s)
	for _, l := range dateLayouts {
		if t, err := time.Parse(l, s); err == nil && t.Year() >= 1900 && t.Year() <= 2200 {
			return t, true
		}
	}
	return time.Time{}, false
}

// textOf renders any value as text for a cell or a Word field.
func textOf(v any) string {
	switch x := v.(type) {
	case nil:
		return ""
	case string:
		return x
	case float64:
		return strconv.FormatFloat(x, 'f', -1, 64)
	case bool:
		if x {
			return "sí"
		}
		return "no"
	case time.Time:
		return x.Format("2006-01-02")
	}
	return strings.TrimSpace(fmt.Sprint(v))
}
