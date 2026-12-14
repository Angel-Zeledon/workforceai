package drive

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/imagenorm"
)

// Structured OCR of scanned PDFs and images (competitive review 2026-12, item 21).
//
// The pages are rendered by the sandbox (the same Renderer an agent uses to look at a page), read by the vision model
// through the runtime gateway (data policy, regions, zero retention and the organization's own keys apply like in any
// other call; with no allowed provider that sees images nothing is sent and the answer says so) and stored page by
// page with the position of every line and the tables. The text of each page then joins the extracted text of the
// file under its "[page N]" marker, so search, indexing, fs.read and citations treat a scan like any other PDF.
//
// A long scan is read in bounded runs (OCR_MAX_PAGES_PER_RUN pages each, a few pages per model call): a run stops at
// the budget or at the cap and says how many pages are still unread, and the next run continues where it stopped;
// pages already read are never read (nor paid) twice.

// OCRStore keeps the structured reading of the pages of a file version.
type OCRStore interface {
	PutPage(ctx context.Context, org, fileID string, version int, p application.OCRPage) error
	// Pages returns the pages read so far, by page number.
	Pages(ctx context.Context, org, fileID string, version int) (map[int]application.OCRPage, error)
	Page(ctx context.Context, org, fileID string, version, page int) (application.OCRPage, bool, error)
}

// OCRReader reads page images (implemented by the orchestrator over the runtime).
type OCRReader interface {
	OCR(ctx context.Context, in application.OCRRequest) (application.OCRResponse, error)
}

// SetOCRStore plugs the store of structured readings; without it scans stay unread, as before.
func (s *Service) SetOCRStore(st OCRStore) { s.ocr = st }

// OCRLimits bound a read.
type OCRLimits struct {
	MaxPages    int // largest document read at all (OCR_MAX_PAGES, default 500)
	PagesPerRun int // pages read by one run (OCR_MAX_PAGES_PER_RUN, default 24)
	PerCall     int // pages per model call (default 4)
}

func (l OCRLimits) norm() OCRLimits {
	if l.MaxPages <= 0 {
		l.MaxPages = 500
	}
	if l.PagesPerRun <= 0 {
		l.PagesPerRun = 24
	}
	if l.PerCall <= 0 {
		l.PerCall = 4
	}
	l.PerCall = min(l.PerCall, 8)
	return l
}

// OCRLimitsFromEnv reads the operator limits.
func OCRLimitsFromEnv() OCRLimits {
	n := func(k string) int { v, _ := strconv.Atoi(strings.TrimSpace(os.Getenv(k))); return max(v, 0) }
	return OCRLimits{MaxPages: n("OCR_MAX_PAGES"), PagesPerRun: n("OCR_MAX_PAGES_PER_RUN"), PerCall: n("OCR_PAGES_PER_CALL")}.norm()
}

// OCR stable codes (reported as the reason of a partial or refused run).
const (
	OCRNeedsNothing  = "nothing_to_read"   // the file has a text layer on every page
	OCRTooManyPages  = "too_many_pages"    // beyond OCR_MAX_PAGES
	OCRUnavailable   = "ocr_unavailable"   // no allowed provider can read images / no renderer
	OCRBudget        = "budget"            // the budget did not allow more pages
	OCRRunCap        = "run_cap"           // the run read its share; ask again for the rest
	OCRFailed        = "ocr_failed"        // the model or the renderer failed
	OCRNotSupported  = "not_supported"     // not a PDF or an image
	OCRPagesOutRange = "pages_out_of_file" // the requested pages are not in the file
)

// OCRProgress is where a file stands after a run.
type OCRProgress struct {
	FileID  string `json:"file_id"`
	Version int    `json:"version"`
	Total   int    `json:"total"`   // pages of the document
	Needed  int    `json:"needed"`  // pages without a text layer
	Done    int    `json:"done"`    // of those, read
	Read    int    `json:"read"`    // read by THIS run
	Partial bool   `json:"partial"` // pages remain unread
	// Reason: why the run stopped before the end ("" = it finished).
	Reason string `json:"reason,omitempty"`
	// CostUSD of this run.
	CostUSD float64 `json:"cost_usd,omitempty"`
}

// OCRService runs the readings.
type OCRService struct {
	Svc    *Service
	Render Renderer
	Reader OCRReader
	Limits OCRLimits
	Vision VisionLimits
	// OnRead is called after a run stored pages, so the index picks the new text up.
	OnRead func(ctx context.Context, org, fileID string)

	mu      sync.Mutex
	running map[string]bool
}

// Page is the structured reading of one page already stored (nothing is read here, nothing is paid). The caller already
// checked that the person may read the file.
func (o *OCRService) Page(ctx context.Context, f File, version, page int) (application.OCRPage, bool, error) {
	if o.Svc == nil || o.Svc.ocr == nil {
		return application.OCRPage{}, false, nil
	}
	if version <= 0 {
		version = f.CurrentVersion
	}
	return o.Svc.ocr.Page(ctx, o.Svc.org(ctx), f.ID, version, page)
}

// ErrOCRBusy: the same file version is being read by another run.
var ErrOCRBusy = errors.New("ocr: already running for this file")

// Run reads the pages of a file version that have no text layer and are not read yet, from..to (0 = all of them).
// The caller already checked that the person may read the file.
func (o *OCRService) Run(ctx context.Context, f File, version, from, to int) (OCRProgress, error) {
	svc := o.Svc
	if svc.ocr == nil || o.Reader == nil {
		return OCRProgress{FileID: f.ID, Reason: OCRUnavailable}, nil
	}
	lim := o.Limits.norm()
	rc, v, err := svc.Open(ctx, f, version)
	if err != nil {
		return OCRProgress{}, err
	}
	defer rc.Close()
	prog := OCRProgress{FileID: f.ID, Version: v.Version}
	org := svc.org(ctx)
	key := org + "\x00" + f.ID + "\x00" + strconv.Itoa(v.Version)
	o.mu.Lock()
	if o.running == nil {
		o.running = map[string]bool{}
	}
	if o.running[key] {
		o.mu.Unlock()
		return prog, ErrOCRBusy
	}
	o.running[key] = true
	o.mu.Unlock()
	defer func() { o.mu.Lock(); delete(o.running, key); o.mu.Unlock() }()

	var needed []int
	switch {
	case isPDFName(f.Name):
		data, err := readBounded(rc, MaxPDFBytes)
		if err != nil {
			return prog, err
		}
		x := extractPDF(data, readExtractCap, nil)
		if !x.Extracted {
			prog.Reason = OCRFailed
			return prog, nil
		}
		prog.Total = x.Pages
		if x.Pages > lim.MaxPages {
			prog.Reason = OCRTooManyPages
			return prog, nil
		}
		needed = x.ImagePages
		if x.Truncated { // the text read stopped early: the pages after it were never looked at
			for p := lastPage(x.Text) + 1; p <= x.Pages; p++ {
				needed = append(needed, p)
			}
		}
		if o.Render == nil {
			prog.Needed = len(needed)
			prog.Reason = OCRUnavailable
			return prog, nil
		}
		return o.readPDF(ctx, f, v.Version, data, needed, from, to, prog, lim)
	case IsImageName(f.Name):
		data, err := readBounded(rc, 10<<20)
		if err != nil {
			return prog, err
		}
		prog.Total = 1
		return o.readImage(ctx, f, v.Version, data, prog, lim)
	}
	prog.Reason = OCRNotSupported
	return prog, nil
}

func lastPage(text string) int {
	n := 0
	for _, m := range pageMarker.FindAllStringSubmatch(text, -1) {
		if p, err := strconv.Atoi(m[1]); err == nil {
			n = max(n, p)
		}
	}
	return n
}

func readBounded(r io.Reader, limit int64) ([]byte, error) {
	b, err := io.ReadAll(io.LimitReader(r, limit+1))
	if err != nil {
		return nil, err
	}
	if int64(len(b)) > limit {
		return nil, errf(ErrTooLarge, "file_too_large", "the file is larger than %d MB: it cannot be read", limit>>20)
	}
	return b, nil
}

// normalizeLocal prepares an image with the memory-safe Go decoders (PNG, JPEG, GIF) when no sandbox renderer exists.
func normalizeLocal(data []byte, vl VisionLimits) (RenderedImage, error) {
	n, err := imagenorm.Normalize(data, imagenorm.Options{MaxSide: vl.MaxSide, MaxBytes: vl.MaxImageBytes})
	if err != nil {
		return RenderedImage{}, err
	}
	return RenderedImage{Mime: n.Mime, Data: n.Data, Width: n.Width, Height: n.Height}, nil
}

func (o *OCRService) readPDF(ctx context.Context, f File, version int, data []byte, needed []int, from, to int, prog OCRProgress, lim OCRLimits) (OCRProgress, error) {
	svc := o.Svc
	org := svc.org(ctx)
	have, err := svc.ocr.Pages(ctx, org, f.ID, version)
	if err != nil {
		return prog, err
	}
	sort.Ints(needed)
	prog.Needed = len(needed)
	var todo []int
	for _, p := range needed {
		if _, done := have[p]; done {
			prog.Done++
			continue
		}
		if from > 0 && p < from || to > 0 && p > to {
			continue
		}
		todo = append(todo, p)
	}
	if (from > 0 || to > 0) && len(todo) == 0 && prog.Done < prog.Needed {
		prog.Reason = OCRPagesOutRange
		prog.Partial = true
		return prog, nil
	}
	if prog.Needed == 0 {
		prog.Reason = OCRNeedsNothing
		return prog, nil
	}
	unread := 0
	for _, p := range needed {
		if _, done := have[p]; !done {
			unread++
		}
	}
	if len(todo) > lim.PagesPerRun {
		todo = todo[:lim.PagesPerRun]
		prog.Reason = OCRRunCap
	}
	vl := o.Vision.withDefaults()
	for i := 0; i < len(todo); i += lim.PerCall {
		batch := todo[i:min(i+lim.PerCall, len(todo))]
		imgs, err := o.Render.RenderPDF(ctx, data, batch, vl.opts())
		if err != nil || len(imgs) == 0 {
			prog.Reason = OCRFailed
			if errors.Is(err, ErrRenderUnavailable) {
				prog.Reason = OCRUnavailable
			}
			break
		}
		parts := make([]application.ImagePart, 0, len(imgs))
		for _, im := range imgs {
			parts = append(parts, application.ImagePart{Name: fmt.Sprintf("%s (page %d)", f.Name, im.Page), Mime: im.Mime, Data: im.Data,
				SourcePath: f.Path, Page: im.Page, Width: im.Width, Height: im.Height})
		}
		resp, err := o.Reader.OCR(ctx, application.OCRRequest{Images: parts})
		if err != nil {
			prog.Reason = ocrReason(err)
			break
		}
		prog.CostUSD += resp.Usage.CostUSD
		asked := map[int]bool{}
		for _, p := range batch {
			asked[p] = true
		}
		for _, p := range resp.Pages {
			if !asked[p.Page] { // a page nobody asked for is never stored
				continue
			}
			p = sanitizeOCRPage(p)
			if err := svc.ocr.PutPage(ctx, org, f.ID, version, p); err != nil {
				return prog, err
			}
			prog.Read++
			prog.Done++
			delete(asked, p.Page)
		}
		if len(asked) > 0 { // the model skipped pages: they stay unread and the run ends there
			prog.Reason = OCRFailed
			break
		}
	}
	prog.Partial = prog.Done < prog.Needed
	if !prog.Partial {
		prog.Reason = ""
	} else if prog.Reason == "" && unread > 0 {
		prog.Reason = OCRRunCap
	}
	if prog.Read > 0 && o.OnRead != nil {
		o.OnRead(ctx, org, f.ID)
	}
	return prog, nil
}

func (o *OCRService) readImage(ctx context.Context, f File, version int, data []byte, prog OCRProgress, lim OCRLimits) (OCRProgress, error) {
	svc := o.Svc
	org := svc.org(ctx)
	prog.Needed = 1
	if _, ok, _ := svc.ocr.Page(ctx, org, f.ID, version, 1); ok {
		prog.Done = 1
		return prog, nil
	}
	vl := o.Vision.withDefaults()
	var img RenderedImage
	var err error
	if o.Render != nil {
		img, err = o.Render.NormalizeImage(ctx, data, "", vl.opts())
	}
	if o.Render == nil || errors.Is(err, ErrRenderUnavailable) {
		n, nerr := normalizeLocal(data, vl)
		img, err = n, nerr
	}
	if err != nil {
		prog.Reason = OCRFailed
		return prog, nil
	}
	resp, err := o.Reader.OCR(ctx, application.OCRRequest{Images: []application.ImagePart{{Name: f.Name, Mime: img.Mime, Data: img.Data,
		SourcePath: f.Path, Page: 1, Width: img.Width, Height: img.Height}}})
	if err != nil {
		prog.Reason = ocrReason(err)
		prog.Partial = true
		return prog, nil
	}
	prog.CostUSD = resp.Usage.CostUSD
	for _, p := range resp.Pages {
		p.Page = 1
		if err := svc.ocr.PutPage(ctx, org, f.ID, version, sanitizeOCRPage(p)); err != nil {
			return prog, err
		}
		prog.Read, prog.Done = 1, 1
		break
	}
	prog.Partial = prog.Done < 1
	if prog.Partial {
		prog.Reason = OCRFailed
	} else if o.OnRead != nil {
		o.OnRead(ctx, org, f.ID)
	}
	return prog, nil
}

// ocrReason turns an error of the model call into a stable reason.
func ocrReason(err error) string {
	var ex *application.Exceeded
	switch {
	case errors.As(err, &ex):
		return OCRBudget
	case errors.Is(err, application.ErrOCRUnavailable):
		return OCRUnavailable
	}
	cf := application.Classify(err)
	switch cf.Code {
	case application.FailOrgBudget, application.FailCallBudget, application.FailNoBalance:
		return OCRBudget
	}
	if strings.Contains(strings.ToLower(err.Error()), "no_allowed_provider") || strings.Contains(strings.ToLower(err.Error()), "vision") {
		return OCRUnavailable
	}
	return OCRFailed
}

// Bounds of what the backend keeps from the model.
const (
	maxOCRLines     = 400
	maxOCRLineChars = 600
	maxOCRTables    = 20
	maxOCRTableRows = 200
	maxOCRTableCols = 30
	maxOCRCellChars = 200
	maxOCRPageChars = 60_000
)

// sanitizeOCRPage bounds and cleans what the model returned: control characters out, boxes inside the page, sizes capped.
func sanitizeOCRPage(p application.OCRPage) application.OCRPage {
	clean := func(s string, n int) string {
		s = strings.Join(strings.FieldsFunc(s, func(r rune) bool { return r == '\n' || r == '\r' || r == '\t' || r < 32 }), " ")
		if r := []rune(s); len(r) > n {
			s = string(r[:n])
		}
		return strings.TrimSpace(s)
	}
	box := func(b application.OCRBox) application.OCRBox {
		if !b.Valid() {
			return application.OCRBox{}
		}
		return b
	}
	out := application.OCRPage{Page: p.Page, Blank: p.Blank}
	chars := 0
	for _, l := range p.Lines {
		t := clean(l.Text, maxOCRLineChars)
		if t == "" || len(out.Lines) >= maxOCRLines || chars+len(t) > maxOCRPageChars {
			continue
		}
		chars += len(t)
		out.Lines = append(out.Lines, application.OCRLine{Text: t, Box: box(l.Box)})
	}
	for _, t := range p.Tables {
		if len(out.Tables) >= maxOCRTables {
			break
		}
		nt := application.OCRTable{Box: box(t.Box)}
		for _, row := range t.Rows {
			if len(nt.Rows) >= maxOCRTableRows {
				break
			}
			cells := make([]string, 0, len(row))
			for _, c := range row {
				if len(cells) >= maxOCRTableCols {
					break
				}
				cells = append(cells, clean(c, maxOCRCellChars))
			}
			nt.Rows = append(nt.Rows, cells)
		}
		if len(nt.Rows) > 0 {
			out.Tables = append(out.Tables, nt)
		}
	}
	if len(out.Lines) == 0 && len(out.Tables) == 0 {
		out.Blank = true
	}
	return out
}

// withOCR joins the structured reading of the pages without a text layer into the extracted text of a PDF.
func (s *Service) withOCR(ctx context.Context, f File, version int, x Extracted) Extracted {
	if s.ocr == nil || !isPDFName(f.Name) || len(x.ImagePages) == 0 {
		return x
	}
	have, err := s.ocr.Pages(ctx, s.org(ctx), f.ID, version)
	if err != nil || len(have) == 0 {
		return x
	}
	x.Text = mergeOCR(x.Text, have)
	left := 0
	for _, p := range x.ImagePages {
		if _, ok := have[p]; !ok {
			left++
		}
	}
	if left == 0 {
		x.Scanned, x.ImagePages = false, nil
		x.Note = "scanned pdf read with OCR"
	} else {
		pages := make([]int, 0, left)
		for _, p := range x.ImagePages {
			if _, ok := have[p]; !ok {
				pages = append(pages, p)
			}
		}
		x.ImagePages = pages
		x.Note = fmt.Sprintf("%d page(s) read with OCR, %d still unread", len(have), left)
	}
	return x
}

// mergeOCR replaces the "(no text layer ...)" placeholder of each page that was read with its text.
func mergeOCR(text string, have map[int]application.OCRPage) string {
	ms := pageMarker.FindAllStringSubmatchIndex(text, -1)
	if len(ms) == 0 {
		return text
	}
	var b strings.Builder
	b.WriteString(text[:ms[0][0]])
	for i, m := range ms {
		end := len(text)
		if i+1 < len(ms) {
			end = ms[i+1][0]
		}
		n, _ := strconv.Atoi(text[m[2]:m[3]])
		body := strings.TrimSpace(text[m[1]:end])
		if p, ok := have[n]; ok && strings.HasPrefix(body, "(no text layer") {
			body = p.Text()
		}
		if i > 0 {
			b.WriteString("\n\n")
		}
		b.WriteString("[page " + strconv.Itoa(n) + "]\n")
		b.WriteString(body)
	}
	return b.String()
}

// ---- in memory (tests, no database) ----

// MemOCRStore keeps the readings in memory.
type MemOCRStore struct {
	mu sync.Mutex
	m  map[string]map[int]application.OCRPage
}

func ocrKey(org, file string, version int) string {
	return org + "\x00" + file + "\x00" + strconv.Itoa(version)
}

// PutPage implements OCRStore.
func (m *MemOCRStore) PutPage(_ context.Context, org, fileID string, version int, p application.OCRPage) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.m == nil {
		m.m = map[string]map[int]application.OCRPage{}
	}
	k := ocrKey(org, fileID, version)
	if m.m[k] == nil {
		m.m[k] = map[int]application.OCRPage{}
	}
	m.m[k][p.Page] = p
	return nil
}

// Pages implements OCRStore.
func (m *MemOCRStore) Pages(_ context.Context, org, fileID string, version int) (map[int]application.OCRPage, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := map[int]application.OCRPage{}
	for k, v := range m.m[ocrKey(org, fileID, version)] {
		out[k] = v
	}
	return out, nil
}

// Page implements OCRStore.
func (m *MemOCRStore) Page(_ context.Context, org, fileID string, version, page int) (application.OCRPage, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	p, ok := m.m[ocrKey(org, fileID, version)][page]
	return p, ok, nil
}
