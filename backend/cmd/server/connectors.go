package main

import (
	"context"
	"log/slog"
	"os"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/connectors"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
)

// wireConnectors builds the network connectors (internal/connectors): the registry, the hub of live links and the HTTP
// side the connector program calls. The connections service gets them as its way to reach internal MCP servers.
// CONNECTOR_DIST_DIR is the folder with the compiled programs (make connector-dist); without it the download route is
// off and the install steps ask IT to place the program themselves.
func wireConnectors(pg *postgres.Store, rec *application.Recorder, log *slog.Logger, uiBase string) (*connectors.Service, *connectors.Handler, error) {
	var st connectors.Store = connectors.NewMemStore()
	if pg != nil {
		st = &postgres.ConnectorStore{S: pg}
	}
	svc, err := connectors.New(connectors.Config{Store: st, ServerURL: inboxBaseURL(uiBase),
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "connector", EntityID: id, Details: d})
		}})
	if err != nil {
		return nil, nil, err
	}
	return svc, &connectors.Handler{Svc: svc, DistDir: strings.TrimSpace(os.Getenv("CONNECTOR_DIST_DIR")), Log: log}, nil
}
