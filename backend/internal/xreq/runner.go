package xreq

import (
	"context"
	"errors"
	"fmt"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
)

// ActorPrefix marks the work a request between departments starts: the actor is the request itself, never a person,
// so the work is the receiving department's own (the agents' permissions of that department, no person's quota and no
// permission of whoever asked).
const ActorPrefix = "xreq:"

// OrchRunner starts the work in the receiving department's office through the orchestrator and reads its report.
type OrchRunner struct {
	Orch  *application.Orchestrator
	Store application.Store
}

var _ Runner = (*OrchRunner)(nil)

// Start submits the work asked FROM the receiving office: only that office's agents, memory and files are used, and
// its budget is charged. The context is fresh on purpose: nothing of the requester's session travels with it.
func (r *OrchRunner) Start(_ context.Context, org, office, requestID, text string) (string, error) {
	if r.Orch == nil {
		return "", errors.New("no orchestrator")
	}
	ctx := application.WithOrg(context.Background(), org)
	ctx = application.WithActor(ctx, ActorPrefix+requestID)
	ctx = application.WithRequestOffice(ctx, office)
	return r.Orch.Submit(ctx, text)
}

// Outcome reads the work: done with its report as Markdown, failed, or still running.
func (r *OrchRunner) Outcome(ctx context.Context, org, workID string) (Outcome, error) {
	req, err := r.Store.GetRequest(ctx, org, workID)
	if err != nil {
		if errors.Is(err, domain.ErrNotFound) {
			return Outcome{State: "failed"}, nil
		}
		return Outcome{}, err
	}
	switch req.Status {
	case domain.RequestFailed, domain.RequestCancelled:
		return Outcome{State: "failed"}, nil
	case domain.RequestDone:
		if req.ReportID == nil {
			return Outcome{State: "running"}, nil
		}
		rep, err := r.Store.GetReport(ctx, org, *req.ReportID)
		if err != nil {
			return Outcome{}, err
		}
		return Outcome{State: "done", Title: rep.Title, Markdown: ReportMarkdown(rep)}, nil
	}
	return Outcome{State: "running"}, nil
}

// ReportMarkdown is the report as the document that goes back to the requester.
func ReportMarkdown(rep domain.Report) string {
	var b strings.Builder
	if rep.Title != "" {
		fmt.Fprintf(&b, "# %s\n\n", rep.Title)
	}
	if rep.Summary != "" {
		b.WriteString(rep.Summary + "\n\n")
	}
	for _, s := range rep.Sections {
		if s.Heading != "" {
			fmt.Fprintf(&b, "## %s\n\n", s.Heading)
		}
		if s.Body != "" {
			b.WriteString(s.Body + "\n\n")
		}
	}
	return strings.TrimSpace(b.String()) + "\n"
}

// DriveFiler puts the delivered result in the requester's department folder.
type DriveFiler struct{ Drive *drive.Service }

var _ Filer = (*DriveFiler)(nil)

// ResultFolder is the subfolder of the requester's department where the answers of other departments land.
const ResultFolder = "Respuestas de otros departamentos"

// Deliver writes the result as a file of the requester's department. A department without a folder (General, or one
// with no drive yet) gets no file: the answer stays in the request.
func (f *DriveFiler) Deliver(ctx context.Context, org, office, name, markdown string) (string, error) {
	if f.Drive == nil {
		return "", nil
	}
	ctx = application.WithOrg(ctx, org)
	folder, err := f.Drive.OfficeFolder(ctx, office)
	if err != nil {
		if errors.Is(err, domain.ErrNotFound) {
			return "", nil
		}
		return "", err
	}
	segs, err := drive.Segments(folder.Path)
	if err != nil {
		return "", err
	}
	dir := drive.JoinPath(append(segs, ResultFolder)...)
	if _, err := f.Drive.Mkdir(ctx, drive.System(), dir); err != nil && !errors.Is(err, domain.ErrConflict) {
		return "", err
	}
	p := dir + "/" + name
	res, err := f.Drive.Write(ctx, drive.System(), drive.WriteInput{Path: p, Data: []byte(markdown), Message: "Respuesta de otro departamento", Source: "xreq"})
	if err != nil {
		return "", err
	}
	return res.File.Path, nil
}
