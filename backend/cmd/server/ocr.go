package main

import (
	"context"
	"log/slog"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/docindex"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/infrastructure/postgres"
)

// wireOCR plugs the structured reading of scans (internal/drive/ocr.go): pages are stored per file version (Postgres, or
// memory without a database), read through the orchestrator (budget, data policy, region and zero-retention are decided
// there, never here) and handed to the passage index once stored. Without a renderer (sandbox) scans stay unread.
func wireOCR(log *slog.Logger, pg *postgres.Store, dsvc *drive.Service, idx *docindex.Service, orch *application.Orchestrator) *drive.OCRService {
	var st drive.OCRStore = &drive.MemOCRStore{}
	if pg != nil {
		st = &postgres.FileOCRStore{S: pg}
	}
	dsvc.SetOCRStore(st)
	svc := &drive.OCRService{Svc: dsvc, Render: renderFromEnv(log), Reader: orch, Limits: drive.OCRLimitsFromEnv(), Vision: drive.VisionLimitsFromEnv()}
	if idx != nil {
		svc.OnRead = func(_ context.Context, org, fileID string) { idx.Notify(org, fileID) }
	}
	return svc
}
