package main

import (
	"archive/tar"
	"compress/gzip"
	"crypto/ed25519"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/license"
	"aiworkforce/backend/internal/sanitize"
)

func TestLicenseKeygenIssueVerifyRoundTrip(t *testing.T) {
	dir := t.TempDir()
	if err := licenseKeygen(dir, "k1"); err != nil {
		t.Fatal(err)
	}
	priv := filepath.Join(dir, "k1.private")
	st, _ := os.Stat(priv)
	if st.Mode().Perm() != 0o600 {
		t.Fatalf("private key mode %v", st.Mode().Perm())
	}
	if err := licenseKeygen(dir, "k1"); err == nil {
		t.Fatal("must refuse to overwrite a private key")
	}
	out := filepath.Join(dir, "acme.wflic")
	p := license.Payload{Customer: "Acme", Edition: "enterprise", Seats: 10, GraceDays: 30}
	if err := licenseIssue(priv, "k1", out, p, time.Now().AddDate(1, 0, 0).Format("2006-01-02"), ""); err != nil {
		t.Fatal(err)
	}
	// verify with the public line the keygen printed: rebuild it from the private key file
	key, err := readPrivateKey(priv)
	if err != nil {
		t.Fatal(err)
	}
	pubFile := filepath.Join(dir, "pub.txt")
	_ = os.WriteFile(pubFile, []byte(license.EncodeKey("k1", key.Public().(ed25519.PublicKey))+"\n"), 0o644)
	if err := licenseVerify(out, pubFile); err != nil {
		t.Fatal(err)
	}
	// a flipped byte in the file must not verify
	raw, _ := os.ReadFile(out)
	bad := filepath.Join(dir, "bad.wflic")
	_ = os.WriteFile(bad, []byte(strings.Replace(string(raw), `"sig": "`, `"sig": "A`, 1)), 0o644)
	if err := licenseVerify(bad, pubFile); err == nil {
		t.Fatal("tampered license verified")
	}
}

func TestIssueRefusesSharedPrivateKey(t *testing.T) {
	dir := t.TempDir()
	if err := licenseKeygen(dir, "k1"); err != nil {
		t.Fatal(err)
	}
	priv := filepath.Join(dir, "k1.private")
	_ = os.Chmod(priv, 0o644)
	err := licenseIssue(priv, "k1", filepath.Join(dir, "x.wflic"), license.Payload{Customer: "A", Edition: "standard"}, "2030-01-01", "")
	if err == nil || !strings.Contains(err.Error(), "readable by other users") {
		t.Fatalf("got %v", err)
	}
}

func TestIssueRejectsInconsistentTerms(t *testing.T) {
	dir := t.TempDir()
	_ = licenseKeygen(dir, "k1")
	priv := filepath.Join(dir, "k1.private")
	if err := licenseIssue(priv, "k1", filepath.Join(dir, "a"), license.Payload{Customer: "A", Perpetual: true}, "2030-01-01", ""); err == nil {
		t.Fatal("perpetual with valid-until accepted")
	}
	if err := licenseIssue(priv, "k1", filepath.Join(dir, "b"), license.Payload{Customer: "A"}, "", ""); err == nil {
		t.Fatal("term license without an end accepted")
	}
}

func TestSupportBundleRedactsSecretsAndPersonalData(t *testing.T) {
	sus := sanitize.NewSuspects()
	sus.Add("super-secret-jwt-value-123456")
	cases := map[string]string{
		`login ok user=maria.lopez@acme.com from 10.20.30.40`:                  "maria.lopez",
		`{"level":"info","msg":"x","token":"Bearer abcDEF123456789xyz"}`:       "abcDEF123456789xyz",
		`using super-secret-jwt-value-123456 to sign`:                          "super-secret-jwt-value-123456",
		`dsn postgres://app:Sup3rP4ssw0rd!@db.corp.local:5432/w`:               "Sup3rP4ssw0rd",
		`tax id AAAA010101AB1 card 4111 1111 1111 1111 phone +52 55 1234 5678`: "4111 1111 1111 1111",
		`api_key=sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789`:            "abcdefghijklmnopqrstuvwxyz0123456789",
		`call from 192.168.4.7 failed`:                                         "192.168.4.7",
	}
	for in, leak := range cases {
		out, ok := RedactLogLine(in, sus)
		if !ok {
			t.Errorf("line dropped unexpectedly: %s", in)
			continue
		}
		if strings.Contains(out, leak) {
			t.Errorf("leaked %q in %q", leak, out)
		}
	}
	for _, in := range []string{
		`{"msg":"chat","prompt":"necesito el contrato de Juan Pérez"}`,
		`{"content":"Estimada Ana, le adjunto la nómina"}`,
	} {
		if _, ok := RedactLogLine(in, sus); ok {
			t.Errorf("a line with user text must be dropped: %s", in)
		}
	}
}

func TestSupportBundleConfigNeverCarriesASecret(t *testing.T) {
	t.Setenv("JWT_SECRET", "abcdefghijklmnopqrstuvwxyz012345")
	t.Setenv("DATABASE_URL", "postgres://u:PassWord99@db.corp.local/w")
	t.Setenv("S3_SECRET_KEY", "s3secretvalue123456")
	t.Setenv("CONNECTIONS_KEK", "kekkekkekkekkekkek")
	t.Setenv("VLLM_BASE_URL", "http://10.1.1.1:8000/v1")
	t.Setenv("DEPLOYMENT_MODE", "onprem")
	cfg := redactedConfig()
	for k, v := range cfg {
		for _, leak := range []string{"abcdefghijklmnopqrstuvwxyz012345", "PassWord99", "s3secretvalue123456", "kekkekkekkekkekkek"} {
			if strings.Contains(v, leak) {
				t.Errorf("%s leaks a secret: %q", k, v)
			}
		}
	}
	if cfg["DEPLOYMENT_MODE"] != "onprem" || cfg["VLLM_BASE_URL"] != "host=10.1.1.1" {
		t.Fatalf("plain settings should show: %v", cfg)
	}
}

func TestWriteTarGzIsReadableAndExclusive(t *testing.T) {
	p := filepath.Join(t.TempDir(), "b.tar.gz")
	if err := writeTarGz(p, map[string][]byte{"a.txt": []byte("hola")}); err != nil {
		t.Fatal(err)
	}
	f, _ := os.Open(p)
	gz, err := gzip.NewReader(f)
	if err != nil {
		t.Fatal(err)
	}
	h, err := tar.NewReader(gz).Next()
	if err != nil || h.Name != "a.txt" {
		t.Fatalf("%v %v", h, err)
	}
	_ = io.Discard
	if err := writeTarGz(p, nil); err == nil {
		t.Fatal("must not overwrite an existing bundle")
	}
}
