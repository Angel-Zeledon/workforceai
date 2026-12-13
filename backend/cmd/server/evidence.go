package main

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/evidence"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/sso"
	"aiworkforce/backend/internal/status"
)

// evidenceSources connects the evidence builder to the stores. inputs is the directory where the host leaves its files
// (deploy/vps/evidence-inputs.sh); it may be empty or missing.
func evidenceSources(pg *postgres.Store, authStore auth.Store, inputs string) evidence.Sources {
	ssoStore := sso.NewPGStore(pg.Pool())
	reviews := pg.AccessReviews()
	return evidence.Sources{
		QueryAudit: pg.QueryAudit,
		VerifyChain: func(ctx context.Context, org string) (audit.Report, error) {
			return application.VerifyChain(ctx, pg, org, nil)
		},
		Campaigns: reviews.ListCampaigns,
		Items:     reviews.ListItems,
		Members: func(ctx context.Context, org string) ([]evidence.Member, error) {
			ms, err := authStore.ListMembers(ctx, org)
			if err != nil {
				return nil, err
			}
			out := make([]evidence.Member, 0, len(ms))
			for _, m := range ms {
				fn := make([]string, 0, len(m.Functions))
				for _, f := range m.Functions {
					fn = append(fn, string(f))
				}
				mfa := false
				if r, err := authStore.GetMFA(ctx, m.UserID); err == nil {
					mfa = r.Enabled()
				}
				out = append(out, evidence.Member{UserID: m.UserID, Email: m.Email, Name: m.Name, Role: string(m.Role), Functions: fn, MFAEnabled: mfa, JoinedAt: m.CreatedAt})
			}
			return out, nil
		},
		Policy: func(ctx context.Context, org string) (evidence.SignInPolicy, error) {
			p, err := ssoStore.GetPolicy(ctx, org)
			if err != nil {
				return evidence.SignInPolicy{}, err
			}
			_, cerr := ssoStore.GetConfig(ctx, org)
			out := evidence.SignInPolicy{RequireMFA: p.RequireMFA, EnforceSSO: p.EnforceSSO, SSOConfigured: cerr == nil, UpdatedBy: p.UpdatedBy}
			if !p.UpdatedAt.IsZero() {
				out.UpdatedAt = p.UpdatedAt.UTC().Format(time.RFC3339)
			}
			return out, nil
		},
		Changes: func(ctx context.Context, per evidence.Period) ([]evidence.Change, error) {
			if inputs != "" {
				if b, err := os.ReadFile(filepath.Join(inputs, "git-log.tsv")); err == nil {
					return evidence.ParseGitLog(b, per), nil
				}
			}
			if _, err := exec.LookPath("git"); err == nil {
				if out, err := exec.CommandContext(ctx, "git", "log", "--date=iso-strict", "--pretty=format:%H%x1f%aI%x1f%an%x1f%s%x1f%D").Output(); err == nil {
					return evidence.ParseGitLog(out, per), nil
				}
			}
			return nil, errors.New("no hay historial de git en este entorno; ejecute deploy/vps/evidence-inputs.sh en el servidor")
		},
		Extras: func(context.Context) ([]evidence.Extra, error) {
			var out []evidence.Extra
			if inputs == "" {
				return nil, nil
			}
			for _, n := range []string{"backup-log.txt", "backup-files.txt"} {
				if b, err := os.ReadFile(filepath.Join(inputs, n)); err == nil && len(b) <= 5<<20 {
					out = append(out, evidence.Extra{Name: n, Data: b})
				}
			}
			return out, nil
		},
		Record: func(ctx context.Context, org, actor, action string, d map[string]any) {
			_ = pg.AddAudit(ctx, org, domain.AuditLog{Actor: actor, Action: action, Entity: "evidence", EntityID: org, Details: d})
		},
	}
}

// wireEvidence turns on the evidence export (POST /compliance/evidence-export) when EVIDENCE_SIGNING_KEY is set, and the
// public status page always.
func wireEvidence(log *slog.Logger, deps *api.Deps, pg *postgres.Store, authStore auth.Store) {
	probes := []status.Probe{
		{ID: "app", Name: "Aplicación web"}, // the page that shows this is itself served by the web app
		{ID: "api", Name: "API"},            // this answer is the API
		{ID: "runtime", Name: "Motor de agentes", Check: func(ctx context.Context) error { _, err := deps.Runtime.Health(ctx); return err }},
	}
	var store status.Store = &status.Mem{}
	if pg != nil {
		probes = append(probes, status.Probe{ID: "database", Name: "Base de datos", Check: pg.Pool().Ping})
		store = &status.PG{Pool: pg.Pool()}
	}
	deps.Status = &status.Service{Store: store, Probes: probes}
	if pg == nil || authStore == nil {
		return
	}
	key, err := evidence.KeyFromEnv(os.Getenv("EVIDENCE_SIGNING_KEY"))
	if err != nil {
		log.Info("evidence export is off (EVIDENCE_SIGNING_KEY not set)")
		return
	}
	deps.Evidence = &evidence.Builder{S: evidenceSources(pg, authStore, os.Getenv("EVIDENCE_INPUTS_DIR")), Key: key, Host: os.Getenv("EVIDENCE_HOST_LABEL")}
}

// runCtlEvidence handles the audit-evidence and status-page commands of `server ctl`:
//
//	server ctl evidence-keygen
//	server ctl evidence-export -org ID -period 2026-01-01..2026-06-30 [-out evidencia.zip] [-actor ctl]
//	server ctl evidence-verify -file evidencia.zip [-fingerprint HUELLA]
//	server ctl incident-open   -title "..." [-body "..."] [-impact minor|major|critical|maintenance] [-components api,database]
//	server ctl incident-update -id inc_... -state investigating|identified|monitoring|resolved [-body "..."]
//	server ctl incident-list
func runCtlEvidence(log *slog.Logger, cmd string, args []string) error {
	cfg := config.Load()
	fs := flag.NewFlagSet(cmd, flag.ContinueOnError)
	org := fs.String("org", cfg.App.OrgID, "organization id")
	period := fs.String("period", "", "evidence-export: FROM..TO as YYYY-MM-DD (TO is included)")
	out := fs.String("out", "", "evidence-export: output file (default evidencia-<org>-<date>.zip)")
	actor := fs.String("actor", "ctl", "evidence-export: who asked (written to the audit trail)")
	file := fs.String("file", "", "evidence-verify: the package")
	fp := fs.String("fingerprint", "", "evidence-verify: the key fingerprint the company gave you")
	title := fs.String("title", "", "incident-open: public title")
	body := fs.String("body", "", "incident-open/update: public text")
	impact := fs.String("impact", "minor", "incident-open: minor, major, critical or maintenance")
	comps := fs.String("components", "", "incident-open: app,api,runtime,database")
	id := fs.String("id", "", "incident-update: incident id")
	state := fs.String("state", "", "incident-update: investigating, identified, monitoring or resolved")
	if err := fs.Parse(args); err != nil {
		return err
	}
	switch cmd {
	case "evidence-keygen":
		_, priv, err := ed25519.GenerateKey(rand.Reader)
		if err != nil {
			return err
		}
		fmt.Println("EVIDENCE_SIGNING_KEY=" + base64.StdEncoding.EncodeToString(priv.Seed()))
		fmt.Println("# Guarde la línea de arriba SOLO en el almacén de secretos (deploy/vps/.env). Entregue al auditor, por otro canal:")
		fmt.Println("# huella de la clave: " + evidence.Fingerprint(priv.Public().(ed25519.PublicKey)))
		return nil
	case "evidence-verify":
		if *file == "" {
			return errors.New("-file is required")
		}
		b, err := os.ReadFile(*file)
		if err != nil {
			return err
		}
		man, err := evidence.Verify(b, *fp)
		if err != nil {
			return err
		}
		fmt.Printf("OK: %d archivos verificados; firmado por la clave %s; periodo %s .. %s; %d fuentes no disponibles\n",
			len(man.Files), man.Signature.Fingerprint, man.From, man.To, len(man.Unavailable))
		return nil
	}
	if cfg.DatabaseURL == "" {
		return errors.New("DATABASE_URL is required")
	}
	ctx := context.Background()
	pg, err := postgres.Open(ctx, postgres.Options{URL: cfg.DatabaseURL, MigrateURL: cfg.MigrateURL, AppRole: cfg.DBAppRole})
	if err != nil {
		return err
	}
	defer pg.Close()
	switch cmd {
	case "evidence-export":
		from, to, err := parsePeriod(*period)
		if err != nil {
			return err
		}
		key, err := evidence.KeyFromEnv(os.Getenv("EVIDENCE_SIGNING_KEY"))
		if err != nil {
			return err
		}
		inputs := firstNonEmptyStr(os.Getenv("EVIDENCE_INPUTS_DIR"), "")
		b := &evidence.Builder{S: evidenceSources(pg, auth.NewPGStore(pg.Pool()), inputs), Key: key, Host: os.Getenv("EVIDENCE_HOST_LABEL")}
		res, err := b.Build(ctx, *org, *actor, evidence.Period{From: from, To: to})
		if err != nil {
			return err
		}
		name := *out
		if name == "" {
			name = fmt.Sprintf("evidencia-%s-%s.zip", *org, time.Now().UTC().Format("20060102"))
		}
		if err := os.WriteFile(name, res.Zip, 0o600); err != nil {
			return err
		}
		fmt.Printf("ok: %s (%d archivos, %d fuentes no disponibles, clave %s)\n", name, len(res.Manifest.Files), len(res.Manifest.Unavailable), res.Manifest.Signature.Fingerprint)
		for _, u := range res.Manifest.Unavailable {
			fmt.Printf("  no disponible: %s: %s\n", u.Source, u.Reason)
		}
		return nil
	case "incident-open", "incident-update", "incident-list":
		svc := &status.Service{Store: &status.PG{Pool: pg.Pool()}, Probes: []status.Probe{{ID: "app"}, {ID: "api"}, {ID: "runtime"}, {ID: "database"}}}
		switch cmd {
		case "incident-open":
			var cs []string
			for _, c := range strings.Split(*comps, ",") {
				if c = strings.TrimSpace(c); c != "" {
					cs = append(cs, c)
				}
			}
			in, err := svc.Open(ctx, "inc_"+time.Now().UTC().Format("20060102T150405"), *title, *body, *impact, cs)
			if err != nil {
				return fmt.Errorf("incidente no válido (título 1-160 caracteres, impacto minor/major/critical/maintenance, componentes app/api/runtime/database): %w", err)
			}
			fmt.Println("ok: " + in.ID)
		case "incident-update":
			in, err := svc.Progress(ctx, *id, *state, *body)
			if err != nil {
				return err
			}
			fmt.Printf("ok: %s -> %s\n", in.ID, in.State)
		default:
			s := svc.Snapshot(ctx)
			for _, in := range s.Incidents {
				fmt.Printf("%s  %-13s %-11s %s\n", in.ID, in.State, in.Impact, in.Title)
			}
		}
		return nil
	}
	return fmt.Errorf("unknown ctl command %q", cmd)
}

// parsePeriod reads "2026-01-01..2026-06-30": both days are included.
func parsePeriod(v string) (time.Time, time.Time, error) {
	a, b, ok := strings.Cut(v, "..")
	if !ok {
		return time.Time{}, time.Time{}, errors.New("-period es obligatorio: DESDE..HASTA, por ejemplo 2026-01-01..2026-06-30")
	}
	from, err1 := time.Parse("2006-01-02", strings.TrimSpace(a))
	to, err2 := time.Parse("2006-01-02", strings.TrimSpace(b))
	if err1 != nil || err2 != nil {
		return time.Time{}, time.Time{}, errors.New("-period: las fechas van como AAAA-MM-DD")
	}
	to = to.AddDate(0, 0, 1)
	if !from.Before(to) {
		return time.Time{}, time.Time{}, errors.New("-period: el inicio debe ser anterior al fin")
	}
	return from.UTC(), to.UTC(), nil
}
