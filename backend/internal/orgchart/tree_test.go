package orgchart

import (
	"context"
	"errors"
	"strings"
	"testing"

	"aiworkforce/backend/internal/domain"
)

func TestNamesAreUniqueAmongSiblingsNotInTheWholeCompany(t *testing.T) {
	deps := []Department{dep("fin", "Finanzas", ""), dep("tes", "Tesorería", "fin"), dep("cxp", "Cuentas por pagar", "fin"),
		dep("p1", "Proveedores nacionales", "cxp"), dep("p2", "proveedores nacionales", "tes")}
	if err := ValidateDepartments(deps); err != nil {
		t.Fatalf("the same name under two branches must be accepted: %v", err)
	}
	deps = append(deps, dep("p3", " Proveedores Nacionales ", "cxp"))
	if err := ValidateDepartments(deps); err == nil || !strings.Contains(err.Error(), "already used") {
		t.Fatalf("two siblings with the same name must be refused: %v", err)
	}
}

func TestMoveDepartmentKeepsTheBranchAndTheAudit(t *testing.T) {
	ctx := context.Background()
	svc, _, _ := newSvc(t)
	var audits []domain.AuditLog
	svc.Audit = func(_ context.Context, a domain.AuditLog) { audits = append(audits, a) }
	fin, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "Finanzas"})
	cxp, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "Cuentas por pagar", ParentID: fin.ID})
	prov, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "Proveedores", ParentID: cxp.ID})
	ven, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "Ventas"})
	moved, err := svc.MoveDepartment(ctx, cxp.ID, ven.ID)
	if err != nil || moved.ParentID != ven.ID {
		t.Fatalf("move = %+v %v", moved, err)
	}
	all, _ := svc.Departments(ctx)
	for _, d := range all {
		if d.ID == prov.ID && d.ParentID != cxp.ID {
			t.Fatalf("the branch must travel with its root: %+v", d)
		}
	}
	last := audits[len(audits)-1]
	if last.Action != "department.moved" || last.Details.(map[string]any)["from_parent_id"] != fin.ID || last.Details.(map[string]any)["parent_id"] != ven.ID {
		t.Fatalf("audit = %+v", last)
	}
	// no loops, no unknown ids, a name already used by the new siblings is refused, and the top level is allowed
	if _, err := svc.MoveDepartment(ctx, cxp.ID, prov.ID); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("under its own child: %v", err)
	}
	if _, err := svc.MoveDepartment(ctx, "ghost", ven.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown: %v", err)
	}
	if _, err := svc.CreateDepartment(ctx, DepartmentInput{Name: "Proveedores", ParentID: ven.ID}); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.MoveDepartment(ctx, prov.ID, ven.ID); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a sibling with the same name: %v", err)
	}
	if top, err := svc.MoveDepartment(ctx, cxp.ID, ""); err != nil || top.ParentID != "" {
		t.Fatalf("to the top level: %+v %v", top, err)
	}
}

func TestDeletingAParentWithChildrenIsRefusedAndMovingTooDeepToo(t *testing.T) {
	ctx := context.Background()
	svc, _, _ := newSvc(t)
	fin, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "Finanzas"})
	cxp, err := svc.CreateDepartment(ctx, DepartmentInput{Name: "Cuentas por pagar", ParentID: fin.ID})
	if err != nil {
		t.Fatal(err)
	}
	if err := svc.DeleteDepartment(ctx, fin.ID); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a parent with children is not deleted: %v", err)
	}
	// a chain as deep as allowed; moving the whole of Finanzas under its end would pass the limit
	last := cxp
	for i := 3; i <= MaxDepth; i++ {
		if last, err = svc.CreateDepartment(ctx, DepartmentInput{Name: "Nivel " + string(rune('A'+i)), ParentID: last.ID}); err != nil {
			t.Fatalf("level %d must be accepted: %v", i, err)
		}
	}
	if _, err := svc.CreateDepartment(ctx, DepartmentInput{Name: "Demasiado profundo", ParentID: last.ID}); err == nil {
		t.Fatal("one level past the limit must be refused")
	}
	other, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "Ventas"})
	child, _ := svc.CreateDepartment(ctx, DepartmentInput{Name: "Mayoreo", ParentID: other.ID})
	if _, err := svc.MoveDepartment(ctx, other.ID, last.ID); err == nil {
		t.Fatal("moving a branch past the depth limit must be refused")
	}
	if err := svc.DeleteDepartment(ctx, child.ID); err != nil {
		t.Fatalf("a leaf is deleted: %v", err)
	}
	if err := svc.DeleteDepartment(ctx, other.ID); err != nil {
		t.Fatalf("it is now a leaf too: %v", err)
	}
}
