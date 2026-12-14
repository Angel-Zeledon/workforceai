package glossary

import (
	"bytes"
	"context"
	"encoding/csv"
	"io"
	"regexp"
	"strconv"
	"strings"

	"github.com/xuri/excelize/v2"

	"aiworkforce/backend/internal/doctemplate"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// Import reads a glossary from an Excel (.xlsx) or a CSV the department already keeps. The first row names the columns:
//
//	término | definición | sinónimos | prohibidas | país      (English names work too: term, definition, aliases,
//	                                                           forbidden, country). Several words go in one cell
//	                                                           separated by ; or |.
//
// Only text is read: a cell that holds a formula is read as the text it shows and never evaluated; a file with macros
// or a password is refused like any template.

const (
	MaxImportBytes = 5 << 20
	MaxImportRows  = 3000
)

// ImportResult says what happened to the rows of a file.
type ImportResult struct {
	Added    int      `json:"added"`
	Skipped  int      `json:"skipped"` // already there, repeated or over the limit
	Invalid  int      `json:"invalid"` // rows without a term or without a definition
	Problems []string `json:"problems,omitempty"`
}

var splitList = regexp.MustCompile(`[;|\n]`)

var headerNames = map[string]string{
	"termino": "term", "palabra": "term", "term": "term", "concepto": "term",
	"definicion": "definition", "significado": "definition", "definition": "definition", "descripcion": "definition",
	"sinonimos": "aliases", "sinonimo": "aliases", "tambien le dicen": "aliases", "aliases": "aliases", "synonyms": "aliases", "alias": "aliases",
	"prohibidas": "forbidden", "prohibidos": "forbidden", "no usar": "forbidden", "no usar:": "forbidden", "forbidden": "forbidden", "palabras prohibidas": "forbidden", "evitar": "forbidden",
	"pais": "country", "country": "country",
}

// Import adds the terms of a file to a layer; terms already there are kept.
func (s *Service) Import(ctx context.Context, org string, v offices.Viewer, scope, ref, fileName string, data []byte) (ImportResult, error) {
	var res ImportResult
	if err := s.writer(ctx, org, v, scope, ref); err != nil {
		return res, err
	}
	if len(data) == 0 || len(data) > MaxImportBytes {
		return res, invalid("el archivo debe pesar entre 1 byte y %d MB", MaxImportBytes>>20)
	}
	var rows [][]string
	var err error
	switch n := strings.ToLower(fileName); {
	case strings.HasSuffix(n, ".xlsx"):
		if _, aerr := doctemplate.Analyze(fileName, data); aerr != nil { // the same safety checks as a template
			return res, invalid("%s", aerr.Error())
		}
		rows, err = xlsxRows(data)
	case strings.HasSuffix(n, ".csv") || strings.HasSuffix(n, ".txt"):
		rows, err = csvRows(data)
	default:
		return res, invalid("sube un Excel (.xlsx) o un CSV")
	}
	if err != nil {
		return res, err
	}
	if len(rows) < 2 {
		return res, invalid("el archivo no tiene filas de datos")
	}
	cols := map[string]int{}
	for i, h := range rows[0] {
		if k, ok := headerNames[key(h)]; ok {
			if _, dup := cols[k]; !dup {
				cols[k] = i
			}
		}
	}
	if _, ok := cols["term"]; !ok {
		return res, invalid("la primera fila debe tener una columna «término» y una «definición»")
	}
	if _, ok := cols["definition"]; !ok {
		return res, invalid("falta la columna «definición»")
	}
	at := func(r []string, k string) string {
		if i, ok := cols[k]; ok && i < len(r) {
			return r[i]
		}
		return ""
	}
	var ins []Input
	for n, r := range rows[1:] {
		if n >= MaxImportRows {
			res.Problems = append(res.Problems, "Solo se leyeron las primeras filas del archivo.")
			break
		}
		in := Input{Term: at(r, "term"), Definition: at(r, "definition"), Country: at(r, "country"),
			Aliases: splitWords(at(r, "aliases")), Forbidden: splitWords(at(r, "forbidden"))}
		if strings.TrimSpace(in.Term) == "" && strings.TrimSpace(in.Definition) == "" {
			continue
		}
		if _, err := build(Input{Term: in.Term, Definition: in.Definition, Country: in.Country, Aliases: in.Aliases, Forbidden: in.Forbidden}, scope, ref, SourceImport, "", v.UserID, s.now()); err != nil {
			res.Invalid++
			if len(res.Problems) < 10 {
				res.Problems = append(res.Problems, "Fila "+strconv.Itoa(n+2)+": "+strings.TrimPrefix(err.Error(), domain.ErrInvalid.Error()+": "))
			}
			continue
		}
		ins = append(ins, in)
	}
	res.Added, res.Skipped, err = s.addMany(ctx, org, v, scope, ref, SourceImport, "", ins)
	if err != nil {
		return res, err
	}
	// the countries the file brings become countries of the layer, so its terms apply
	cs, _ := s.Store.Countries(ctx, org, scope, ref)
	changed := false
	for _, in := range ins {
		if c, _ := normalizeCountry(in.Country); c != "" && !contains(cs, c) {
			cs, changed = append(cs, c), true
		}
	}
	if changed {
		err = s.Store.SetCountries(ctx, org, scope, ref, cs)
	}
	return res, err
}

func splitWords(s string) []string {
	var out []string
	for _, p := range splitList.Split(s, -1) {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}

func xlsxRows(data []byte) ([][]string, error) {
	f, err := excelize.OpenReader(bytes.NewReader(data), excelize.Options{UnzipSizeLimit: 64 << 20, UnzipXMLSizeLimit: 32 << 20})
	if err != nil {
		return nil, invalid("no se pudo leer el Excel")
	}
	defer f.Close()
	names := f.GetSheetList()
	if len(names) == 0 {
		return nil, invalid("el Excel no tiene hojas")
	}
	it, err := f.Rows(names[0])
	if err != nil {
		return nil, invalid("no se pudo leer la primera hoja")
	}
	defer it.Close()
	var out [][]string
	for it.Next() && len(out) <= MaxImportRows+1 {
		cols, err := it.Columns()
		if err != nil {
			break
		}
		out = append(out, cols)
	}
	return out, nil
}

func csvRows(data []byte) ([][]string, error) {
	data = bytes.TrimPrefix(data, []byte("\xef\xbb\xbf"))
	comma := ','
	first := data
	if i := bytes.IndexByte(data, '\n'); i > 0 {
		first = data[:i]
	}
	if bytes.Count(first, []byte(";")) > bytes.Count(first, []byte(",")) {
		comma = ';'
	} else if bytes.Count(first, []byte("\t")) > bytes.Count(first, []byte(",")) {
		comma = '\t'
	}
	r := csv.NewReader(bytes.NewReader(data))
	r.Comma, r.FieldsPerRecord, r.LazyQuotes = comma, -1, true
	var out [][]string
	for len(out) <= MaxImportRows+1 {
		rec, err := r.Read()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, invalid("el CSV no se pudo leer")
		}
		out = append(out, rec)
	}
	return out, nil
}
