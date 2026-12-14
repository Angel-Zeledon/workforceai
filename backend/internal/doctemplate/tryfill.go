package doctemplate

import (
	"context"
	"fmt"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// TryFill fills a template with sample data to see its validation report, without delivering anything. Only who may
// change the template does it (a draft included): it is how the leader checks the confirmed columns.
func (s *Service) TryFill(ctx context.Context, org string, v offices.Viewer, id string, in FillInput) (Report, error) {
	t, write, err := s.load(ctx, org, v, id)
	if err != nil {
		return Report{}, err
	}
	if !write {
		return Report{}, fmt.Errorf("%w: solo quien dirige el departamento puede probar la plantilla", domain.ErrForbidden)
	}
	b, ok, err := s.Store.Content(ctx, org, id, t.Version)
	if err != nil {
		return Report{}, err
	}
	if !ok {
		return Report{}, notFound()
	}
	_, rep, err := Fill(t.Format, b, t.Mapping, in)
	if err != nil {
		if IsRefused(err) {
			return Report{}, invalid("%s", err.Error())
		}
		return Report{}, err
	}
	if s.Terms != nil && t.Scope == ScopeOffice {
		for _, f := range s.Terms.Check(ctx, org, t.Ref, textOfInput(in)) {
			rep.add(LevelWarn, "forbidden_term", "forbidden_term", "", "%s", f)
		}
	}
	return rep, nil
}
