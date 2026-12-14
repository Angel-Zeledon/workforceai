package postgres

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/domain"
)

// Working records of marketing and direction (migration 1500): round trip with the sealed audience and the embargo,
// upsert, and tenant isolation under RLS.
func TestBizRecStorePostgres(t *testing.T) {
	st := testStore(t).Store
	bs := &BizRecStore{S: st}
	ctx := context.Background()
	seedOrg(t, st, "org-b1")
	seedOrg(t, st, "org-b2")
	at := time.Now().UTC().Truncate(time.Microsecond)
	until := at.Add(time.Hour)
	r := bizrec.Record{ID: "r1", Kind: bizrec.KindBoardPack, OfficeID: "", Status: "draft", Audience: []string{"u-sec"}, Embargo: true, EmbargoUntil: &until,
		Data: []byte(`{"title":"Consejo"}`), CreatedBy: "u-sec", CreatedAt: at, UpdatedAt: at}
	if err := bs.Put(ctx, "org-b1", r); err != nil {
		t.Fatal(err)
	}
	got, err := bs.Get(ctx, "org-b1", "r1")
	if err != nil || !got.Sealed() || got.Audience[0] != "u-sec" || !got.Embargo || got.EmbargoUntil == nil || !got.EmbargoUntil.Equal(until) {
		t.Fatalf("get %+v %v", got, err)
	}
	if _, err := bs.Get(ctx, "org-b2", "r1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another org reads it: %v", err)
	}
	if l, _ := bs.List(ctx, "org-b2", ""); len(l) != 0 {
		t.Fatalf("another org lists %+v", l)
	}
	r.Status, r.Audience, r.UpdatedAt = "released", []string{"u-sec", "u-1"}, at.Add(time.Minute)
	if err := bs.Put(ctx, "org-b1", r); err != nil {
		t.Fatal(err)
	}
	if l, _ := bs.List(ctx, "org-b1", bizrec.KindBoardPack); len(l) != 1 || l[0].Status != "released" || len(l[0].Audience) != 2 {
		t.Fatalf("list %+v", l)
	}
	// an unsealed record comes back with no audience
	if err := bs.Put(ctx, "org-b1", bizrec.Record{ID: "r2", Kind: bizrec.KindClaim, CreatedAt: at, UpdatedAt: at}); err != nil {
		t.Fatal(err)
	}
	if g, _ := bs.Get(ctx, "org-b1", "r2"); g.Sealed() {
		t.Fatal("an unsealed record came back sealed")
	}
}
