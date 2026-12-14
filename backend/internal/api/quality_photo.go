package api

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/imagenorm"
)

// The photo of an incident (Calidad y EHS). The person takes it in the form; it is kept as a file of the drive in the folder
// of THEIR department (the same attachment the report then cites, which qehsops only accepts when the person can read it),
// stripped of its metadata (location, device), and read by the same OCR as every scan: through the orchestrator, so the data
// policy, the budget and zero retention decide, never this file. What the reading finds (a sign, a label, a lot number) comes
// back as a draft text for the person to confirm or edit; with no allowed reader the photo is still kept and the form says so.

type qualityPhotoReq struct {
	OfficeID string `json:"office_id"` // the department of the person: where it happened
	Name     string `json:"name"`
	Data     string `json:"data_base64"`
}

type qualityPhotoRes struct {
	Path   string `json:"path"`
	Text   string `json:"text"`             // what the reading found; may be empty
	Reason string `json:"reason,omitempty"` // why nothing was read: ocr_unavailable, budget, ocr_failed
}

const incidentPhotoFolder = "Incidentes"

func (s *server) mountQualityPhoto(r chi.Router, write func(http.Handler) http.Handler) {
	r.With(write).Post("/quality/photos", ep(s, 201, func(c context.Context, o string, a bizrec.Actor, _ *http.Request, in qualityPhotoReq) (any, error) {
		return s.saveIncidentPhoto(c, o, a, in)
	}))
}

func (s *server) saveIncidentPhoto(ctx context.Context, org string, a bizrec.Actor, in qualityPhotoReq) (qualityPhotoRes, error) {
	var out qualityPhotoRes
	if s.Drive == nil {
		return out, bizrec.Refuse(domain.ErrInvalid, "qe_photo_unavailable")
	}
	if a.ID == "" {
		return out, bizrec.NotAllowed("ofi_other_office")
	}
	site := strings.TrimSpace(in.OfficeID)
	view := s.QualityOps.View(ctx, org)
	if site == "" {
		return out, bizrec.BadInput("ofi_not_found")
	}
	if !view.Member(a, site) {
		return out, bizrec.NotAllowed("ofi_other_office") // a photo is kept in the folder of a department that is the person's
	}
	raw, err := b64(in.Data)
	if err != nil || len(raw) == 0 {
		return out, bizrec.BadInput("ofi_bad_file")
	}
	img, err := imagenorm.Normalize(raw, imagenorm.Options{})
	if err != nil {
		return out, bizrec.BadInput("qe_photo_not_image")
	}
	folder, err := s.Drive.OfficeFolder(ctx, site)
	if err != nil {
		return out, bizrec.Refuse(domain.ErrNotFound, "qe_photo_no_folder")
	}
	segs, err := drive.Segments(folder.Path)
	if err != nil {
		return out, bizrec.Refuse(domain.ErrNotFound, "qe_photo_no_folder")
	}
	dir := drive.JoinPath(append(segs, incidentPhotoFolder)...)
	if _, err := s.Drive.Mkdir(ctx, drive.Human(a.ID), dir); err != nil && !errors.Is(err, domain.ErrConflict) {
		return out, bizrec.Refuse(domain.ErrForbidden, "qe_photo_save")
	}
	ext := ".jpg"
	if strings.Contains(img.Mime, "png") {
		ext = ".png"
	}
	path := fmt.Sprintf("%s/incidente-%s-%s%s", dir, time.Now().UTC().Format("20060102-150405"), bizrec.NewID()[:6], ext)
	wr, err := s.Drive.Write(ctx, drive.Human(a.ID), drive.WriteInput{Path: path, Data: img.Data, Source: "incident_photo", Message: "Foto de incidente"})
	if err != nil {
		return out, bizrec.Refuse(domain.ErrForbidden, "qe_photo_save")
	}
	out.Path = wr.File.Path
	if s.OCR == nil {
		out.Reason = drive.OCRUnavailable
		return out, nil
	}
	prog, err := s.OCR.Run(ctx, wr.File, 0, 1, 1)
	if err != nil {
		out.Reason = drive.OCRFailed
		return out, nil
	}
	if p, found, perr := s.OCR.Page(ctx, wr.File, 0, 1); perr == nil && found {
		out.Text = strings.TrimSpace(p.Text())
		if len(out.Text) > 900 {
			out.Text = out.Text[:900]
		}
	} else {
		out.Reason = prog.Reason
		if out.Reason == "" {
			out.Reason = drive.OCRFailed
		}
	}
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: a.ID, Action: "quality.incident_photo", Entity: "file", EntityID: wr.File.ID,
			Details: map[string]any{"office": site, "read": out.Text != "", "reason": out.Reason}})
	}
	return out, nil
}
