package byok

import (
	"bytes"
	"context"
	"encoding/base64"
	"errors"
	"io"
	"testing"
	"time"

	"aiworkforce/backend/internal/objstore"
	"aiworkforce/backend/internal/vault"
)

func setup(t *testing.T) (*Manager, *LocalKMS, *time.Time) {
	t.Helper()
	k := NewLocalKMS()
	now := time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)
	m := &Manager{Store: NewMemStore(), KMS: map[string]KMS{"local": k}, TTL: 30 * time.Second, Now: func() time.Time { return now }}
	return m, k, &now
}

func TestSealOpenRoundTripAndBinding(t *testing.T) {
	m, k, _ := setup(t)
	ctx := context.Background()
	ref := k.CreateKey("cmk-1")
	if _, err := m.Enable(ctx, "org-a", "u-ti", "local", ref); err != nil {
		t.Fatal(err)
	}
	sealed, err := m.Seal(ctx, "org-a", "orgs/org-a/f1", []byte("balance sheet"))
	if err != nil || !IsSealed(sealed) || bytes.Contains(sealed, []byte("balance")) {
		t.Fatalf("seal = %q %v", sealed, err)
	}
	if len(sealed) != len("balance sheet")+Overhead {
		t.Fatalf("overhead is %d, constant says %d", len(sealed)-len("balance sheet"), Overhead)
	}
	if got, err := m.Open(ctx, "org-a", "orgs/org-a/f1", sealed); err != nil || string(got) != "balance sheet" {
		t.Fatalf("open = %q %v", got, err)
	}
	if _, err := m.Open(ctx, "org-a", "orgs/org-a/OTHER", sealed); !errors.Is(err, ErrBadData) {
		t.Fatalf("sealed data moved to another place opened: %v", err)
	}
	// another company, even with its own key, cannot open it
	k.CreateKey("cmk-2")
	if _, err := m.Enable(ctx, "org-b", "u", "local", "cmk-2"); err != nil {
		t.Fatal(err)
	}
	if _, err := m.Open(ctx, "org-b", "orgs/org-a/f1", sealed); !errors.Is(err, ErrBadData) {
		t.Fatalf("another company opened it: %v", err)
	}
}

func TestEnableValidations(t *testing.T) {
	m, k, _ := setup(t)
	ctx := context.Background()
	if _, err := m.Enable(ctx, "o", "u", "aws-kms", "x"); !errors.Is(err, ErrUnknownKMS) {
		t.Fatalf("unknown kms: %v", err)
	}
	if _, err := m.Enable(ctx, "o", "u", "local", "no-such-key"); !errors.Is(err, ErrKeyRevoked) {
		t.Fatalf("missing key must be refused: %v", err)
	}
	k.CreateKey("c")
	if _, err := m.Enable(ctx, "o", "u", "local", ""); err == nil {
		t.Fatal("empty key reference accepted")
	}
	if _, err := m.Enable(ctx, "o", "u", "local", "c"); err != nil {
		t.Fatal(err)
	}
	if _, err := m.Enable(ctx, "o", "u", "local", "c"); err == nil {
		t.Fatal("a second Enable would replace the data key and lose everything sealed so far")
	}
	if _, err := m.Seal(ctx, "no-key-org", "x", []byte("a")); !errors.Is(err, ErrNotEnabled) {
		t.Fatalf("a company without a key: %v", err)
	}
}

func TestRevokedKeyNeverServesCachedData(t *testing.T) {
	m, k, _ := setup(t)
	ctx := context.Background()
	k.CreateKey("cmk")
	m.Enable(ctx, "org-a", "u", "local", "cmk")
	sealed, _ := m.Seal(ctx, "org-a", "a", []byte("secret"))
	if _, err := m.Open(ctx, "org-a", "a", sealed); err != nil { // warms the cache
		t.Fatal(err)
	}
	if _, err := m.Revoke(ctx, "org-a", "u-ti", "left the group"); err != nil {
		t.Fatal(err)
	}
	if _, err := m.Open(ctx, "org-a", "a", sealed); !errors.Is(err, ErrKeyRevoked) {
		t.Fatalf("revoked company still served from the cache: %v", err)
	}
	if _, err := m.Seal(ctx, "org-a", "a", []byte("new")); !errors.Is(err, ErrKeyRevoked) {
		t.Fatalf("revoked company can still seal: %v", err)
	}
	if m.cache["org-a"].dek != nil {
		t.Fatal("the DEK is still in memory after the revocation")
	}
	// restoring needs the key to work again
	k.SetRevoked("cmk", true)
	if _, err := m.Restore(ctx, "org-a", "u"); err == nil {
		t.Fatal("restored while the customer key is still disabled")
	}
	k.SetRevoked("cmk", false)
	if _, err := m.Restore(ctx, "org-a", "u"); err != nil {
		t.Fatal(err)
	}
	if got, err := m.Open(ctx, "org-a", "a", sealed); err != nil || string(got) != "secret" {
		t.Fatalf("after the restore = %q %v", got, err)
	}
}

func TestRevocationInTheCustomersKMSIsHonoredWhenTheCacheExpires(t *testing.T) {
	m, k, now := setup(t)
	ctx := context.Background()
	k.CreateKey("cmk")
	m.Enable(ctx, "org-a", "u", "local", "cmk")
	sealed, _ := m.Seal(ctx, "org-a", "a", []byte("secret"))
	m.Open(ctx, "org-a", "a", sealed)
	k.SetRevoked("cmk", true) // the company disables its key in ITS console
	*now = now.Add(31 * time.Second)
	if _, err := m.Open(ctx, "org-a", "a", sealed); !errors.Is(err, ErrKeyRevoked) {
		t.Fatalf("after the TTL a KMS revocation must close the door: %v", err)
	}
	if c, _, _ := m.Status(ctx, "org-a"); c.Status != StatusRevoked || c.RevokedBy != "system" {
		t.Fatalf("the refusal must be recorded: %+v", c)
	}
	// and it stays closed for every later call, KMS or not
	k.SetRevoked("cmk", false)
	if _, err := m.Open(ctx, "org-a", "a", sealed); !errors.Is(err, ErrKeyRevoked) {
		t.Fatalf("a refused company stays revoked until it is restored: %v", err)
	}
}

func TestKMSOutageFailsClosedButIsNotARevocation(t *testing.T) {
	m, k, now := setup(t)
	ctx := context.Background()
	k.CreateKey("cmk")
	m.Enable(ctx, "org-a", "u", "local", "cmk")
	sealed, _ := m.Seal(ctx, "org-a", "a", []byte("secret"))
	*now = now.Add(time.Minute)
	k.SetDown("cmk", true)
	if _, err := m.Open(ctx, "org-a", "a", sealed); !errors.Is(err, ErrKeyUnavailable) {
		t.Fatalf("outage = %v", err)
	}
	k.SetDown("cmk", false)
	if got, err := m.Open(ctx, "org-a", "a", sealed); err != nil || string(got) != "secret" {
		t.Fatalf("after the outage = %q %v", got, err)
	}
}

func TestEncryptedStore(t *testing.T) {
	m, k, _ := setup(t)
	ctx := context.Background()
	inner := objstore.NewMemory()
	es := &EncryptedStore{Inner: inner, M: m}
	key := objstore.OrgKey("org-a", "files", "f1")

	// before the company has a key: plain
	if _, err := es.Put(ctx, key, bytes.NewReader([]byte("old file")), -1, objstore.PutOptions{}); err != nil {
		t.Fatal(err)
	}
	k.CreateKey("cmk")
	m.Enable(ctx, "org-a", "u", "local", "cmk")
	if got := read(t, es, key); got != "old file" {
		t.Fatalf("a file from before the key must still read: %q", got)
	}
	key2 := objstore.OrgKey("org-a", "files", "f2")
	info, err := es.Put(ctx, key2, bytes.NewReader([]byte("new file")), 8, objstore.PutOptions{SHA256: objstore.SumBytes([]byte("new file"))})
	if err != nil || info.Size != 8 || info.SHA256 != objstore.SumBytes([]byte("new file")) {
		t.Fatalf("put = %+v %v", info, err)
	}
	raw, _, _ := inner.Get(ctx, key2)
	stored, _ := io.ReadAll(raw)
	if !IsSealed(stored) || bytes.Contains(stored, []byte("new file")) {
		t.Fatalf("the object store holds the clear text: %q", stored)
	}
	if got := read(t, es, key2); got != "new file" {
		t.Fatalf("read = %q", got)
	}
	if h, err := es.Head(ctx, key2); err != nil || h.Size != 8 {
		t.Fatalf("head = %+v %v", h, err)
	}
	if h, _ := es.Head(ctx, key); h.Size != 8 {
		t.Fatalf("head of a plain file = %+v", h)
	}
	if _, err := es.Put(ctx, objstore.OrgKey("org-a", "x"), bytes.NewReader([]byte("abc")), -1,
		objstore.PutOptions{SHA256: "deadbeef"}); err == nil {
		t.Fatal("a wrong digest was accepted")
	}

	// a sealed file copied to another key (or company) does not open
	raw, _, _ = inner.Get(ctx, key2)
	b, _ := io.ReadAll(raw)
	inner.Put(ctx, objstore.OrgKey("org-a", "files", "copy"), bytes.NewReader(b), int64(len(b)), objstore.PutOptions{})
	if _, _, err := es.Get(ctx, objstore.OrgKey("org-a", "files", "copy")); !errors.Is(err, ErrBadData) {
		t.Fatalf("a moved sealed file opened: %v", err)
	}
	inner.Put(ctx, objstore.OrgKey("org-b", "files", "f2"), bytes.NewReader(b), int64(len(b)), objstore.PutOptions{})
	if _, _, err := es.Get(ctx, objstore.OrgKey("org-b", "files", "f2")); err == nil {
		t.Fatal("another company's path served the sealed bytes")
	}

	// revoked: sealed files never come back as ciphertext, and nothing new is written
	m.Revoke(ctx, "org-a", "u", "")
	if _, _, err := es.Get(ctx, key2); !errors.Is(err, ErrKeyRevoked) {
		t.Fatalf("revoked read = %v", err)
	}
	if _, err := es.Put(ctx, objstore.OrgKey("org-a", "files", "f3"), bytes.NewReader([]byte("z")), 1, objstore.PutOptions{}); !errors.Is(err, ErrKeyRevoked) {
		t.Fatalf("revoked write = %v", err)
	}
	// a company that never had a key is untouched
	if _, err := es.Put(ctx, objstore.OrgKey("org-c", "f"), bytes.NewReader([]byte("plain")), 5, objstore.PutOptions{}); err != nil {
		t.Fatal(err)
	}
	if got := read(t, es, objstore.OrgKey("org-c", "f")); got != "plain" {
		t.Fatalf("org-c = %q", got)
	}
}

func read(t *testing.T, s objstore.Store, key string) string {
	t.Helper()
	rc, _, err := s.Get(context.Background(), key)
	if err != nil {
		t.Fatalf("get %s: %v", key, err)
	}
	defer rc.Close()
	b, _ := io.ReadAll(rc)
	return string(b)
}

func TestVaultKeepsItsKeysUnderTheCompanyKey(t *testing.T) {
	m, k, _ := setup(t)
	ctx := context.Background()
	kek := base64.StdEncoding.EncodeToString(bytes.Repeat([]byte{7}, 32))
	w, err := vault.NewEnvKeyWrapper(kek)
	if err != nil {
		t.Fatal(err)
	}
	repo := vault.NewMemRepo()
	v := vault.New(repo, w)
	v.Org = m
	// a secret stored BEFORE the company has its own key
	if _, err := v.Put(ctx, "org-a", "conn-1", vault.KindAPIKey, vault.NewSecret([]byte("sk-before-0123456789")), "u", nil); err != nil {
		t.Fatal(err)
	}
	k.CreateKey("cmk")
	if _, err := m.Enable(ctx, "org-a", "u", "local", "cmk"); err != nil {
		t.Fatal(err)
	}
	if err := v.RewrapKeys(ctx, "org-a"); err != nil { // moves the vault's data keys under the company's key
		t.Fatal(err)
	}
	keys, _ := repo.ListDataKeys(ctx, "org-a")
	for _, dk := range keys {
		if dk.KEKID[:5] != vault.OrgKEKPrefix {
			t.Fatalf("a data key is still under the platform key: %q", dk.KEKID)
		}
	}
	use := func(conn string) (string, error) {
		var got string
		err := v.Use(ctx, "org-a", conn, func(s vault.Secret) error { got = string(s.Reveal()); return nil })
		return got, err
	}
	if got, err := use("conn-1"); err != nil || got != "sk-before-0123456789" {
		t.Fatalf("use = %q %v", got, err)
	}
	if _, err := v.Put(ctx, "org-a", "conn-2", vault.KindAPIKey, vault.NewSecret([]byte("sk-after-0123456789")), "u", nil); err != nil {
		t.Fatal(err)
	}
	// the company revokes its key: the platform key must NOT be a way back in
	m.Revoke(ctx, "org-a", "u", "")
	for _, c := range []string{"conn-1", "conn-2"} {
		if _, err := use(c); !errors.Is(err, ErrKeyRevoked) {
			t.Fatalf("%s after the revocation = %v", c, err)
		}
	}
	if _, err := v.Put(ctx, "org-a", "conn-3", vault.KindAPIKey, vault.NewSecret([]byte("sk-new-0123456789012")), "u", nil); !errors.Is(err, ErrKeyRevoked) {
		t.Fatalf("a new secret of a revoked company must be refused, not stored under the platform key: %v", err)
	}
	// another company keeps working with the platform key
	if _, err := v.Put(ctx, "org-z", "c", vault.KindAPIKey, vault.NewSecret([]byte("sk-other-0123456789")), "u", nil); err != nil {
		t.Fatal(err)
	}
}
