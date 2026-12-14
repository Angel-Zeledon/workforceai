package glossary

import (
	"context"

	"aiworkforce/backend/internal/offices"
)

// CheckText is Check for a person: the office must be one they can enter (or empty: the company's glossary).
func (s *Service) CheckText(ctx context.Context, org string, v offices.Viewer, office, text string) ([]string, error) {
	if office != "" && office != offices.GeneralID {
		if _, _, err := s.rights(ctx, org, v, ScopeOffice, office); err != nil {
			return nil, err
		}
	}
	return s.Check(ctx, org, office, text), nil
}
