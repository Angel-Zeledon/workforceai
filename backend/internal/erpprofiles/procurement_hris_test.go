package erpprofiles

import "testing"

func TestProcurementAndHRISProfiles(t *testing.T) {
	for _, id := range []string{"sap_ariba", "coupa", "jaggaer", "workday", "successfactors", "bamboohr", "factorial", "personio", "greenhouse", "lever", "icims"} {
		p, ok := Get(id)
		if !ok {
			t.Fatalf("missing profile %s", id)
		}
		reads, writes := 0, 0
		for _, tl := range p.Tools {
			if tl.Kind == Read {
				reads++
			} else {
				writes++
			}
		}
		if reads < 3 || writes < 3 {
			t.Errorf("%s: %d reads and %d writes: a profile must say both", id, reads, writes)
		}
	}
	// a write is never a read, whatever the label of the server says
	for _, c := range []struct{ profile, name, desc string }{
		{"coupa", "approve_requisition", "Returns the requisition"}, {"workday", "update_worker", "Gets a worker"},
		{"greenhouse", "reject_application", ""}, {"sap_ariba", "create_purchase_order", "Reads an order"},
	} {
		if ok, r := CanBeReadOnly(c.profile, c.name, c.desc); ok {
			t.Errorf("%s/%s may be read-only: %+v", c.profile, c.name, r)
		}
	}
	// the reads are reads
	for _, c := range []struct{ profile, name string }{{"coupa", "list_requisitions"}, {"workday", "get_worker"}, {"greenhouse", "search_candidates"}, {"icims", "get_person"}, {"jaggaer", "get_rfx"}} {
		if ok, r := CanBeReadOnly(c.profile, c.name, ""); !ok {
			t.Errorf("%s/%s should read: %+v", c.profile, c.name, r)
		}
	}
	// what the profiles leave out fails closed: a compensation or bank tool of an HRIS is not a read
	for _, c := range []struct{ profile, name string }{{"workday", "update_salary"}, {"successfactors", "update_compensation"}, {"bamboohr", "set_bank_account"}, {"personio", "delete_employee"}} {
		if ok, r := CanBeReadOnly(c.profile, c.name, ""); ok {
			t.Errorf("%s/%s must not be read-only: %+v", c.profile, c.name, r)
		}
	}
	if r := Classify("coupa", "create_payment", ""); !r.Critical || r.Duty != DutyPayment {
		t.Errorf("a payment of the procurement suite must carry its duty: %+v", r)
	}
	if r := Classify("sap_ariba", "update_supplier", ""); !r.Critical || r.Duty != DutySupplierMaster {
		t.Errorf("%+v", r)
	}
}
