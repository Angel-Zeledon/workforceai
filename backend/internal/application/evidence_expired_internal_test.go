package application

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/domain"
)

// A procedure past its review date is never cited: by path or by file id the figure ends "not verified" with the reason
// "document_expired" (the person is told it is out of date); a document in force, or with no validity record, is cited as always.
func TestACitationToAnExpiredDocumentIsNeverVerified(t *testing.T) {
	sop := ReadSource{Kind: SourceFile, FileID: "f-sop", Path: "/Operaciones/sop-bloqueo.pdf", Version: 1, Hash: "h"}
	v := checkFor(nil, contrato, sop)
	v.o.docExpired = func(_ context.Context, _, path string) bool { return path == "/Operaciones/sop-bloqueo.pdf" }
	for _, ref := range []string{"file:/Operaciones/sop-bloqueo.pdf", "file:f-sop", "file:/Operaciones/sop-bloqueo.pdf#p=2"} {
		c, keep := v.check(domain.Citation{Value: "$48,500", Ref: ref})
		if !keep || c.Status != domain.CitationUnverified || c.Reason != ReasonExpired || c.Source != nil {
			t.Errorf("%s: %+v", ref, c)
		}
	}
	if c, _ := v.check(domain.Citation{Value: "$48,500", Ref: "file:/Legal/contrato.pdf"}); c.Status != domain.CitationVerified {
		t.Fatalf("a document in force: %+v", c)
	}
	v.o.docExpired = nil
	if c, _ := v.check(domain.Citation{Value: "$48,500", Ref: "file:/Operaciones/sop-bloqueo.pdf"}); c.Status != domain.CitationVerified {
		t.Fatalf("without the validity check: %+v", c)
	}
}
