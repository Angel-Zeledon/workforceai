package main

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/license"
)

// runCtlLicense is the vendor's and the customer's license tooling (docs/onprem/licencias.md). Nothing here calls a server.
//
//	server ctl license-keygen  -out DIR [-kid k1]          VENDOR, once: writes DIR/<kid>.private (0600) and prints the public line
//	server ctl license-issue   -key FILE -kid k1 -customer "Acme" -edition enterprise -seats 500 -departments 20 \
//	                           -valid-until 2028-01-31 [-grace-days 30] [-modules core,api] [-bound-to INSTALL_ID] -out acme.wflic
//	server ctl license-issue   -key FILE -kid k1 -customer "Acme" -perpetual -maintenance-until 2028-12-31 ...
//	server ctl license-verify  -file acme.wflic [-pub FILE]   anyone: does it verify (with this build's keys, or -pub)
//	server ctl license-show                                  the license installed on this server and its state
//	server ctl license-fingerprint                           the installation id a license can be bound to
//
// The private key is the vendor's most sensitive secret: it lives outside the product, never in an image, never in the
// repository, never on a customer machine. license-issue refuses a key file that is group/world readable.
func runCtlLicense(log *slog.Logger, cmd string, args []string) error {
	fs := flag.NewFlagSet(cmd, flag.ContinueOnError)
	out := fs.String("out", "", "output file (license-issue) or directory (license-keygen)")
	kid := fs.String("kid", "k1", "key id")
	keyFile := fs.String("key", "", "license-issue: private key file")
	customer := fs.String("customer", "", "license-issue: customer name")
	edition := fs.String("edition", "enterprise", "license-issue: edition name ("+strings.Join(license.KnownEditions, "|")+")")
	seats := fs.Int("seats", 0, "license-issue: people; 0 = unlimited")
	depts := fs.Int("departments", 0, "license-issue: departments; 0 = unlimited")
	modules := fs.String("modules", "", "license-issue: comma separated modules ("+strings.Join(license.KnownModules, ",")+"); empty = all")
	until := fs.String("valid-until", "", "license-issue: end of the term, YYYY-MM-DD (term licenses)")
	grace := fs.Int("grace-days", license.DefaultGraceDays, "license-issue: days of full operation after the end before read-only")
	perpetual := fs.Bool("perpetual", false, "license-issue: perpetual license")
	maint := fs.String("maintenance-until", "", "license-issue: perpetual: builds released after this date are not covered, YYYY-MM-DD")
	bound := fs.String("bound-to", "", "license-issue: installation id (license-fingerprint) the license is tied to")
	id := fs.String("id", "", "license-issue: license id (default: generated)")
	file := fs.String("file", "", "license-verify: the license file")
	pub := fs.String("pub", "", "license-verify: a public key file (kid:key lines) instead of this build's keys")
	if err := fs.Parse(args); err != nil {
		return err
	}
	switch cmd {
	case "license-keygen":
		return licenseKeygen(*out, *kid)
	case "license-issue":
		return licenseIssue(*keyFile, *kid, *out, license.Payload{
			ID: strings.TrimSpace(*id), Customer: strings.TrimSpace(*customer), Edition: *edition, Seats: *seats, Departments: *depts,
			Modules: splitCSV(*modules), GraceDays: *grace, Perpetual: *perpetual, BoundTo: strings.TrimSpace(*bound),
		}, *until, *maint)
	case "license-verify":
		return licenseVerify(*file, *pub)
	case "license-show":
		return licenseShow()
	case "license-fingerprint":
		return licenseFingerprint()
	}
	return fmt.Errorf("unknown license command %q", cmd)
}

func splitCSV(s string) []string {
	var out []string
	for _, p := range strings.Split(s, ",") {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}

const privateKeyPrefix = "wfai-license-private-v1:"

func licenseKeygen(dir, kid string) error {
	if dir == "" {
		return errors.New("-out DIR is required (a directory OUTSIDE the repository)")
	}
	if strings.TrimSpace(kid) == "" || strings.ContainsAny(kid, ": \t\n") {
		return errors.New("-kid must be a short word without spaces or colons")
	}
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	path := filepath.Join(dir, kid+".private")
	if _, err := os.Stat(path); err == nil {
		return fmt.Errorf("%s already exists: refusing to overwrite a private key", path)
	}
	if err := os.WriteFile(path, []byte(privateKeyPrefix+base64.RawURLEncoding.EncodeToString(priv)+"\n"), 0o600); err != nil {
		return err
	}
	fmt.Printf("Private key written to %s (keep it OFFLINE, back it up; whoever has it can issue licenses).\n", path)
	fmt.Println("Public line to add to backend/internal/license/keys/vendor_public_keys.txt (or pass with -ldflags):")
	fmt.Println(license.EncodeKey(kid, pub))
	return nil
}

func readPrivateKey(path string) (ed25519.PrivateKey, error) {
	st, err := os.Stat(path)
	if err != nil {
		return nil, err
	}
	if st.Mode().Perm()&0o077 != 0 && os.PathSeparator == '/' {
		return nil, fmt.Errorf("%s is readable by other users: chmod 600 it (a license key must not be shared)", path)
	}
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	s := strings.TrimSpace(string(b))
	if !strings.HasPrefix(s, privateKeyPrefix) {
		return nil, errors.New("not a license private key file")
	}
	raw, err := base64.RawURLEncoding.DecodeString(strings.TrimPrefix(s, privateKeyPrefix))
	if err != nil || len(raw) != ed25519.PrivateKeySize {
		return nil, errors.New("malformed private key")
	}
	return ed25519.PrivateKey(raw), nil
}

func licenseDay(s string) (*time.Time, error) {
	if strings.TrimSpace(s) == "" {
		return nil, nil
	}
	t, err := time.Parse("2006-01-02", strings.TrimSpace(s))
	if err != nil {
		return nil, fmt.Errorf("date %q: use YYYY-MM-DD", s)
	}
	// the whole last day counts
	end := t.Add(24*time.Hour - time.Second).UTC()
	return &end, nil
}

func licenseIssue(keyFile, kid, out string, p license.Payload, until, maint string) error {
	if keyFile == "" || out == "" {
		return errors.New("-key FILE and -out FILE are required")
	}
	priv, err := readPrivateKey(keyFile)
	if err != nil {
		return err
	}
	if p.ValidUntil, err = licenseDay(until); err != nil {
		return err
	}
	if p.MaintenanceUntil, err = licenseDay(maint); err != nil {
		return err
	}
	if p.Perpetual && p.ValidUntil != nil {
		return errors.New("a perpetual license has no -valid-until (use -maintenance-until)")
	}
	if p.ID == "" {
		b := make([]byte, 6)
		_, _ = rand.Read(b)
		p.ID = "L-" + time.Now().UTC().Format("20060102") + "-" + hex.EncodeToString(b)
	}
	p.IssuedAt = time.Now().UTC().Truncate(time.Second)
	raw, err := license.Sign(priv, kid, p)
	if err != nil {
		return err
	}
	// Prove the file verifies with the matching public key before handing it out.
	pub := priv.Public().(ed25519.PublicKey)
	if _, err := license.Verify(raw, license.KeySet{kid: pub}); err != nil {
		return fmt.Errorf("self-check failed: %w", err)
	}
	if err := os.WriteFile(out, raw, 0o644); err != nil {
		return err
	}
	fmt.Printf("License %s for %q written to %s\n", p.ID, p.Customer, out)
	return nil
}

func licenseVerify(file, pubFile string) error {
	if file == "" {
		return errors.New("-file is required")
	}
	raw, err := os.ReadFile(file)
	if err != nil {
		return err
	}
	var keys license.KeySet
	if pubFile != "" {
		b, err := os.ReadFile(pubFile)
		if err != nil {
			return err
		}
		keys, err = license.ParseKeys(string(b))
		if err != nil {
			return err
		}
	} else if keys, err = license.VendorKeys(); err != nil {
		return err
	}
	l, err := license.Verify(raw, keys)
	if err != nil {
		return fmt.Errorf("the license does NOT verify: %w", err)
	}
	st := license.Evaluate(l, time.Now().UTC(), time.Time{})
	fmt.Printf("Valid signature. Customer %q, edition %s, id %s, seats %d, departments %d, state now: %s\n", l.Customer, l.Edition, l.ID, l.Seats, l.Departments, st.State)
	return nil
}

func licenseShow() error {
	cfg := config.Load()
	if cfg.DatabaseURL == "" {
		return errors.New("DATABASE_URL is required")
	}
	ctx := context.Background()
	conn, err := pgx.Connect(ctx, cfg.DatabaseURL)
	if err != nil {
		return err
	}
	defer conn.Close(ctx)
	var raw string
	if err := conn.QueryRow(ctx, `SELECT raw FROM onprem_license WHERE id = 1`).Scan(&raw); err != nil {
		fmt.Println("No license uploaded to this server (state: missing).")
		return nil
	}
	keys, _ := license.VendorKeys()
	l, err := license.Verify([]byte(raw), keys)
	if err != nil {
		fmt.Printf("The stored license does not verify: %v\n", err)
		return nil
	}
	st := license.Evaluate(l, time.Now().UTC(), time.Time{})
	fmt.Printf("%s (%s), id %s: %s; read-only=%v\n", l.Customer, l.Edition, l.ID, st.State, st.ReadOnly)
	return nil
}

// licenseFingerprint prints the random installation id generated at the first start (table onprem_clock).
func licenseFingerprint() error {
	cfg := config.Load()
	if cfg.DatabaseURL == "" {
		return errors.New("DATABASE_URL is required")
	}
	ctx := context.Background()
	conn, err := pgx.Connect(ctx, cfg.DatabaseURL)
	if err != nil {
		return err
	}
	defer conn.Close(ctx)
	var id string
	if err := conn.QueryRow(ctx, `SELECT install_id FROM onprem_clock WHERE id = 1`).Scan(&id); err != nil || id == "" {
		return errors.New("this installation has no id yet: start the server once with DEPLOYMENT_MODE=onprem (it is generated at the first start)")
	}
	fmt.Println(id)
	return nil
}
