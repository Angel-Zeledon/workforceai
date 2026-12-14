package main

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync/atomic"

	"aiworkforce/backend/internal/doctemplate"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/glossary"
)

// templateHook gives the drive tool (built early, with the workspaces) access to «Mi plantilla» and the glossary (built
// with "Cómo trabajamos", later): the services are plugged in with set, and until then the agent is told that there
// are no templates and no glossary. It implements drive.TemplateSource and drive.TermChecker.
type templateHook struct {
	tpl   atomic.Pointer[doctemplate.Service]
	gloss atomic.Pointer[glossary.Service]
}

var docHook = &templateHook{}

func (h *templateHook) set(t *doctemplate.Service, g *glossary.Service) {
	h.tpl.Store(t)
	h.gloss.Store(g)
}

var (
	_ drive.TemplateSource = (*templateHook)(nil)
	_ drive.TermChecker    = (*templateHook)(nil)
)

// Fill implements drive.TemplateSource.
func (h *templateHook) Fill(ctx context.Context, org, office, person, selector string, values map[string]any, tables map[string][]map[string]any) (drive.TemplateFill, error) {
	svc := h.tpl.Load()
	if svc == nil {
		return drive.TemplateFill{}, errors.New("this organization has no document templates")
	}
	res, err := svc.Fill(ctx, org, office, person, selector, doctemplate.FillInput{Values: values, Tables: tables})
	if err != nil {
		switch {
		case errors.Is(err, domain.ErrNotFound):
			return drive.TemplateFill{}, fmt.Errorf("there is no template «%s» for your department (see fs.templates for the ones you can use)", selector)
		case errors.Is(err, domain.ErrInvalid):
			return drive.TemplateFill{}, errors.New(strings.TrimPrefix(err.Error(), domain.ErrInvalid.Error()+": "))
		}
		return drive.TemplateFill{}, errors.New("the template could not be filled right now")
	}
	out := drive.TemplateFill{Ext: "." + res.Template.Format, Template: res.Template.Name, TemplateID: res.Template.ID, Version: res.Template.Version,
		HasErrors: res.Data == nil || res.Report.Errors() > 0, Report: res.Report.Summary(), Warnings: res.Report.Warnings(), Data: res.Data}
	return out, nil
}

// Describe implements drive.TemplateSource.
func (h *templateHook) Describe(ctx context.Context, org, office, person string) string {
	svc := h.tpl.Load()
	if svc == nil {
		return ""
	}
	return svc.Describe(ctx, org, office, person)
}

// Check implements drive.TermChecker.
func (h *templateHook) Check(ctx context.Context, org, office, text string) []string {
	g := h.gloss.Load()
	if g == nil {
		return nil
	}
	return g.Check(ctx, org, office, text)
}
