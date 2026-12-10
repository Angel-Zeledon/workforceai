package drive_test

import (
	"crypto/sha256"
	"encoding/hex"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/drive"
)

// The read of a file names the version AND the hash of the content that was read; a refused read leaves no source,
// and an edited file reads with its new version and new hash (the hash is the server's, never the agent's).
func TestReadSourcesCarryVersionAndHashAndRefusedReadsLeaveNone(t *testing.T) {
	e := newAgentEnv(t)
	body1 := []byte("Pago a Acme: 500 USD\n")
	e.put(t, "/Clients/Acme/pagos.txt", body1)
	gw := &drive.GatewayTool{FS: e.fs}
	call := application.GatewayCall{Org: "o1", AgentID: "sales", Tool: "fs", Action: "read", Args: map[string]any{"path": "/Clients/Acme/pagos.txt"}}

	if res := gw.Run(e.ctx, call, false); len(res.Sources) != 0 {
		t.Fatalf("an agent that may not read the file gets no source: %+v", res.Sources)
	}
	if _, err := e.svc.AddGrant(e.ctx, drive.Human("u"), "sales", "/Clients/Acme"); err != nil {
		t.Fatal(err)
	}
	sum := func(b []byte) string { h := sha256.Sum256(b); return hex.EncodeToString(h[:]) }
	res := gw.Run(e.ctx, call, false)
	if len(res.Sources) != 1 || res.Sources[0].Version != 1 || res.Sources[0].Hash != sum(body1) {
		t.Fatalf("read source: %+v (want sha256 %s)", res.Sources, sum(body1))
	}
	body2 := []byte("Pago a Acme: 5000 USD\n")
	e.put(t, "/Clients/Acme/pagos.txt", body2)
	res = gw.Run(e.ctx, call, false)
	if len(res.Sources) != 1 || res.Sources[0].Version != 2 || res.Sources[0].Hash != sum(body2) || res.Sources[0].Hash == sum(body1) {
		t.Fatalf("the edited file reads with its new version and hash: %+v", res.Sources)
	}
}
