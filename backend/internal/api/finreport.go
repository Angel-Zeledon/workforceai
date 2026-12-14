package api

import (
	"encoding/base64"
	"encoding/json"
	"errors"
	"net/http"
	"strings"

	"aiworkforce/backend/internal/bankstmt"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finreport"
)

const finReportBodyLimit = 160 << 20

// POST /finance/report (multipart): the person drops their own files (a ZIP of XML invoices, a bank statement, a ledger
// export) and the backend computes the report in code (internal/finreport). Stateless: nothing is stored or posted; the
// person downloads the result. Fields: kind, args (JSON), mappings (JSON, role -> column mapping); every other part is a
// file, named "<role>" or "file" (role bank|ledger|counterparty for reconciliation).
//
//	200 {summary, data, warnings, pending, files:[{name, content_base64}]}
//	200 {code:"needs_mapping", role, headers, preview}   (the columns were not recognized: the person picks them once)
//	400 invalid     413 too_large
func (s *server) postFinanceReport(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, finReportBodyLimit)
	if err := r.ParseMultipartForm(32 << 20); err != nil {
		var mbe *http.MaxBytesError
		if errors.As(err, &mbe) {
			codeErr(w, http.StatusRequestEntityTooLarge, "too_large", "the files exceed the upload limit")
			return
		}
		s.fail(w, errors.Join(domain.ErrInvalid, err))
		return
	}
	req := finreport.Request{Kind: strings.ToLower(r.FormValue("kind")), Args: map[string]any{}, Mappings: map[string]bankstmt.Mapping{}}
	if v := r.FormValue("args"); v != "" && json.Unmarshal([]byte(v), &req.Args) != nil {
		s.fail(w, domain.ErrInvalid)
		return
	}
	if v := r.FormValue("mappings"); v != "" && json.Unmarshal([]byte(v), &req.Mappings) != nil {
		s.fail(w, domain.ErrInvalid)
		return
	}
	if r.MultipartForm != nil {
		for field, hs := range r.MultipartForm.File {
			for _, h := range hs {
				f, err := h.Open()
				if err != nil {
					s.fail(w, domain.ErrInvalid)
					return
				}
				b := make([]byte, 0, h.Size)
				buf := make([]byte, 64<<10)
				for {
					n, rerr := f.Read(buf)
					b = append(b, buf[:n]...)
					if rerr != nil {
						break
					}
				}
				f.Close()
				role := strings.ToLower(field)
				if role == "file" || role == "files" {
					role = ""
				}
				req.Sources = append(req.Sources, finreport.Source{Name: h.Filename, Role: role, Data: b})
			}
		}
	}
	out, err := finreport.Build(req)
	var nm *finreport.NeedsMappingError
	switch {
	case errors.As(err, &nm):
		head := nm.Guess.Headers
		if len(head) == 0 && len(nm.Guess.Preview) > 0 {
			head = nm.Guess.Preview[0]
		}
		writeJSON(w, http.StatusOK, map[string]any{"code": "needs_mapping", "role": nm.Role, "headers": head, "preview": nm.Guess.Preview})
	case errors.Is(err, finreport.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", strings.TrimPrefix(err.Error(), finreport.ErrInvalid.Error()+": "))
	case err != nil:
		s.fail(w, err)
	default:
		files := make([]map[string]any, 0, len(out.Files))
		for _, f := range out.Files {
			files = append(files, map[string]any{"name": f.Name, "content_base64": base64.StdEncoding.EncodeToString(f.Data)})
		}
		writeJSON(w, http.StatusOK, map[string]any{"summary": out.Summary, "data": out.Data, "warnings": out.Warnings,
			"pending": out.Pending, "mapping_used": out.MappingUsed, "files": files})
	}
}
