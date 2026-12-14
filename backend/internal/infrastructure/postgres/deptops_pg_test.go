package postgres

import (
	"context"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/bizrec/biztest"
	"aiworkforce/backend/internal/deptops"
)

// The ceiling of a framework contract holds across SERVER INSTANCES: two services with their own connection pools
// (as two servers would have) place 20 concurrent orders of 1 000 against a ceiling of 10 000 and exactly 10 go through.
func TestFrameworkCeilingHoldsAcrossInstancesPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, biztest.Org)
	second, err := Open(ctx, Options{URL: env.rawURL, AppRole: "app_user"})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(second.Close)

	now := time.Date(2026, 12, 14, 9, 0, 0, 0, time.UTC)
	mk := func(st *Store) *deptops.Service {
		core := biztest.Core(t, &now)
		core.Store = &BizRecStore{S: st}
		return deptops.New(core)
	}
	a, b := mk(env.Store), mk(second)
	lead, member := biztest.MkLead, biztest.MkMem
	const org, off = biztest.Org, biztest.Marketing

	sp, err := a.SaveSupplier(ctx, org, member, "", deptops.SupplierInput{OfficeID: off, Name: "Proveedora SA", Country: "MX", TaxID: "PRO010101AB1"})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := a.AddDoc(ctx, org, member, sp.ID, deptops.DocInput{Type: deptops.DocTax, Expires: "2027-12-31"}); err != nil {
		t.Fatal(err)
	}
	fw, err := a.SaveFramework(ctx, org, lead, deptops.FrameworkInput{OfficeID: off, SupplierID: sp.ID, Name: "Marco", Categories: []string{"Papelería"},
		Ceiling: 10000, Currency: "MXN", From: "2026-01-01", To: "2027-12-31"})
	if err != nil {
		t.Fatal(err)
	}
	in := deptops.OrderInput{OfficeID: off, SupplierID: sp.ID, DeptID: off, Category: "Papelería", Amount: 1000, Currency: "MXN", FrameworkID: fw.ID}

	var wg sync.WaitGroup
	var mu sync.Mutex
	ok := 0
	for i := 0; i < 20; i++ {
		svc := a
		if i%2 == 1 {
			svc = b
		}
		wg.Add(1)
		go func() {
			defer wg.Done()
			r, err := svc.PlaceOrder(ctx, org, member, in)
			if err == nil && r.Committed {
				mu.Lock()
				ok++
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	if ok != 10 {
		t.Fatalf("%d orders of 1 000 went through a ceiling of 10 000 across two instances", ok)
	}
	l, err := b.Frameworks(ctx, org, lead, off)
	if err != nil || len(l) != 1 || l[0].Consumed != 10000 || l[0].Remaining != 0 {
		t.Fatalf("%v %+v", err, l)
	}
}
