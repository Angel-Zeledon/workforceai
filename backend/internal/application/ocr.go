package application

import (
	"context"
	"errors"
	"strings"

	"aiworkforce/backend/internal/domain"
)

// Structured OCR (competitive review 2026-12, item 21): the pages of a scanned PDF or an image are read by a vision
// model into lines of text WITH their position on the page and the tables they contain, so that a citation can
// point to «página 7, esta zona» and not only to the file. The model call goes through the same runtime gateway as
// any other call: the data policy, the regions, zero retention and the organization's own keys apply exactly as they
// do to an agent that looks at an image, and when no allowed provider can see images the answer is «not available»
// (the pages are never sent anywhere else).

// UsageOCR is the ledger kind of a structured-OCR call.
const UsageOCR domain.UsageKind = "ocr"

// ocrTokensPerImage is what the budget reserves for one page image (the same ceiling the runtime uses).
const ocrTokensPerImage = 1600

func init() { defaultCallMaxTokens[UsageOCR] = 3500 }

// OCRBox is a rectangle on a page, in fractions of the page (0..1), origin at the top left.
type OCRBox struct {
	X float64 `json:"x"`
	Y float64 `json:"y"`
	W float64 `json:"w"`
	H float64 `json:"h"`
}

// Valid says the box lies inside the page.
func (b OCRBox) Valid() bool {
	return b.W > 0 && b.H > 0 && b.X >= 0 && b.Y >= 0 && b.X+b.W <= 1.0001 && b.Y+b.H <= 1.0001
}

// OCRLine is one line of text and where it is.
type OCRLine struct {
	Text string `json:"text"`
	Box  OCRBox `json:"box"`
}

// OCRTable is a table found on a page: its position and its cells row by row.
type OCRTable struct {
	Box  OCRBox     `json:"box"`
	Rows [][]string `json:"rows"`
}

// OCRPage is the structured reading of one page.
type OCRPage struct {
	Page   int        `json:"page"`
	Lines  []OCRLine  `json:"lines"`
	Tables []OCRTable `json:"tables,omitempty"`
	// Blank: the page has no text at all (a separator, a photo without words).
	Blank bool `json:"blank,omitempty"`
}

// Text is the page as plain text, line by line; a table is written row by row with tabs between cells.
func (p OCRPage) Text() string {
	var b strings.Builder
	for _, l := range p.Lines {
		if t := strings.TrimSpace(l.Text); t != "" {
			b.WriteString(t)
			b.WriteByte('\n')
		}
	}
	for _, t := range p.Tables {
		for _, row := range t.Rows {
			b.WriteString(strings.Join(row, "\t"))
			b.WriteByte('\n')
		}
	}
	return strings.TrimRight(b.String(), "\n")
}

// OCRRequest is POST /v1/ocr: the page images (already normalized by the drive) and the language of the document.
type OCRRequest struct {
	Images []ImagePart `json:"images"`
	Locale string      `json:"locale,omitempty"`
}

// OCRResponse is the structured reading of the pages that came in.
type OCRResponse struct {
	Pages    []OCRPage `json:"pages"`
	Usage    Usage     `json:"usage"`
	Provider string    `json:"provider,omitempty"`
	Model    string    `json:"model,omitempty"`
}

// OCRRuntime is the runtime capability behind POST /v1/ocr.
type OCRRuntime interface {
	OCR(ctx context.Context, in OCRRequest) (OCRResponse, error)
}

// ErrOCRUnavailable: the runtime cannot read pages (not configured, or no allowed provider can see images).
var ErrOCRUnavailable = errors.New("ocr: not available")

// OCR reads page images through the runtime like any other model call: budget reservation first (an *Exceeded error
// when there is no money), usage in the ledger. It never falls back to anything local: a page that cannot be read by
// an allowed model stays unread, and the caller says so.
func (o *Orchestrator) OCR(ctx context.Context, in OCRRequest) (OCRResponse, error) {
	rt, ok := o.rt.(OCRRuntime)
	if !ok || len(in.Images) == 0 {
		return OCRResponse{}, ErrOCRUnavailable
	}
	if in.Locale == "" {
		in.Locale = o.loadStyle(ctx).Locale
	}
	est := struct{ P string }{strings.Repeat("x", int(float64(ocrTokensPerImage)*guardCharsPerToken)*len(in.Images))}
	res, ex := o.chatReserve(ctx, assistantID, UsageOCR, est)
	if ex != nil {
		return OCRResponse{}, ex
	}
	cctx, cancel := context.WithTimeout(ctx, 6*o.chatTimeout())
	defer cancel()
	resp, err := rt.OCR(cctx, in)
	if err != nil {
		res.Release()
		if ctx.Err() != nil {
			return OCRResponse{}, ctx.Err()
		}
		cf := Classify(err)
		o.rec.Audit(ctx, domain.AuditLog{Actor: assistantID, Action: "ocr.failed", Entity: "drive", EntityID: "ocr",
			Details: map[string]any{"pages": len(in.Images), "code": cf.Code, "ref": cf.Ref}})
		return OCRResponse{}, err
	}
	o.chatRecordUsage(ctx, assistantID, resp.Usage, res)
	return resp, nil
}
