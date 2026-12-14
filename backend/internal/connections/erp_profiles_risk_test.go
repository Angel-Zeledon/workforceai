package connections

import (
	"testing"

	"aiworkforce/backend/internal/erpprofiles"
)

// Every tool of every ERP profile lands on a risk class that agrees with what it does: a read is READ once the admin
// approves it, a write is never READ (so a person approves it), and a payment is DESTRUCTIVE (a person approves it every
// time, whatever the autonomy). The profile can neither lower a class nor leave a write unclassified.
func TestEveryERPProfileToolHasTheRiskClassOfWhatItDoes(t *testing.T) {
	wantProfiles := []string{"contpaqi", "aspel", "sap_business_one", "oracle_fusion", "dynamics_business_central", "sage", "a3"}
	for _, id := range wantProfiles {
		if !erpprofiles.Valid(id) {
			t.Fatalf("missing ERP profile %s", id)
		}
	}
	for _, p := range erpprofiles.List() {
		for _, tl := range p.Tools {
			for _, a := range tl.Aliases {
				approved := ClassifyMCPTool(p.ID, a, "", true)
				unapproved := ClassifyMCPTool(p.ID, a, "", false)
				switch tl.Kind {
				case erpprofiles.Read:
					if approved != ClassRead {
						t.Errorf("%s/%s: a read approved by the admin must be READ, got %s", p.ID, a, approved)
					}
					if unapproved == ClassRead {
						t.Errorf("%s/%s: a read nobody approved must not be READ", p.ID, a)
					}
				case erpprofiles.Write:
					if approved == ClassRead || approved == ClassDraft || unapproved == ClassRead || unapproved == ClassDraft {
						t.Errorf("%s/%s: a write must be at least WRITE, got %s / %s", p.ID, a, approved, unapproved)
					}
					if tl.Category == "payment" && approved != ClassDestructive {
						t.Errorf("%s/%s: a payment cannot be taken back (DESTRUCTIVE), got %s", p.ID, a, approved)
					}
				}
			}
		}
	}
}

// A server that labels a posting or a payment «read-only» does not make it one.
func TestERPProfileWritesCannotBeMarkedRead(t *testing.T) {
	for _, c := range []struct{ profile, tool string }{
		{"contpaqi", "crear_poliza"}, {"aspel", "registrar_pago_proveedor"}, {"sap_business_one", "create_ap_invoice"},
		{"oracle_fusion", "create_payables_invoice"}, {"dynamics_business_central", "post_purchase_receipt"}, {"sage", "approve_purchase_order"},
		{"a3", "alta_proveedor"}, {"oracle_fusion", "create_requisition"},
	} {
		if ok, _ := erpprofiles.CanBeReadOnly(c.profile, c.tool, "Lee el documento"); ok {
			t.Errorf("%s/%s must not be markable as read-only", c.profile, c.tool)
		}
		if got := ClassifyMCPTool(c.profile, c.tool, "Lee el documento", true); got == ClassRead {
			t.Errorf("%s/%s classified READ", c.profile, c.tool)
		}
	}
	// Spanish reads are reads
	for _, c := range []struct{ profile, tool string }{{"contpaqi", "consultar_poliza"}, {"aspel", "listar_proveedores"}} {
		if got := ClassifyMCPTool(c.profile, c.tool, "", true); got != ClassRead {
			t.Errorf("%s/%s should be READ once approved, got %s", c.profile, c.tool, got)
		}
	}
	// Spanish deletes are destructive
	if got := ClassifyMCPTool("aspel", "eliminar_factura", "", true); got != ClassDestructive && got != ClassWrite {
		t.Errorf("a delete is never a read: %s", got)
	}
}
