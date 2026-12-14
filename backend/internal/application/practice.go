package application

import (
	"context"

	"aiworkforce/backend/internal/domain"
)

// PracticeClassifier says whether a request is practice work (made with the sample files of a department's practice mode).
// It is the SERVER that decides, from the department's state and the files the request names; the person's wording of it
// (a tag, a prefix) decides nothing, so it cannot be spoofed or stripped.
type PracticeClassifier func(ctx context.Context, org, office, text string) bool

// SetPracticeClassifier installs the classifier (nil: no request is practice).
func (o *Orchestrator) SetPracticeClassifier(c PracticeClassifier) { o.practice = c }

func (o *Orchestrator) classifyPractice(ctx context.Context, office, text string) bool {
	return o.practice != nil && office != "" && o.practice(ctx, o.org(ctx), office, text)
}

// PracticeIDs are the ids of the practice requests of an organization, for the reports that read tasks or usage by request.
func PracticeIDs(ctx context.Context, st interface {
	ListRequests(ctx context.Context, orgID string) ([]domain.Request, error)
}, org string) (map[string]bool, error) {
	reqs, err := st.ListRequests(ctx, org)
	if err != nil {
		return nil, err
	}
	out := map[string]bool{}
	for _, r := range reqs {
		if r.Practice {
			out[r.ID] = true
		}
	}
	return out, nil
}
