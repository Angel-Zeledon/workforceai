package main

import (
	"context"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/notifytext"
)

// noticeTitle is the text of a push: when the service sent a CODE (title) with its arguments (body) it is written in the
// language of the company (es, en, pt); any other title keeps the text the service gave.
func noticeTitle(ctx context.Context, cfg *application.OrgConfig, org, title, body string) string {
	loc := ""
	if cfg != nil {
		loc = cfg.Locale(application.WithOrg(ctx, org), "")
	}
	if s, ok := notifytext.Render(loc, title, body); ok {
		return s
	}
	if body != "" {
		return title + ": " + body
	}
	return title
}
