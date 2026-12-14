package main

import (
	"archive/tar"
	"bufio"
	"compress/gzip"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"os"
	"regexp"
	"runtime"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/onprem"
	"aiworkforce/backend/internal/sanitize"
)

// runCtlSupport writes the support bundle the customer's IT sends to the vendor when something needs help
// (docs/onprem/operacion.md). It is built to contain NO personal data and NO secret:
//
//	server ctl support-bundle -out bundle.tar.gz [-log server.log -log runtime.log ...] [-max-log-lines 5000]
//
// Contents: version and build, the doctor's result, the configuration as "set / not set" plus the hosts of the endpoints
// (never a value that can hold a secret), the offline audit, the migration count, aggregate counts of what the install holds
// (organizations, people, agents, requests: numbers only) and the tail of the log files given, redacted: secrets, tokens,
// e-mail addresses, phone numbers, tax ids, card and account numbers and IP addresses are masked, and any line that still
// looks like request content is dropped. The customer can open the .tar.gz and read it before sending.
func runCtlSupport(log *slog.Logger, args []string) error {
	fs := flag.NewFlagSet("support-bundle", flag.ContinueOnError)
	out := fs.String("out", "support-bundle.tar.gz", "output file")
	maxLines := fs.Int("max-log-lines", 5000, "lines kept from the end of each log file")
	var logs multiFlag
	fs.Var(&logs, "log", "a log file to include (redacted); repeatable")
	if err := fs.Parse(args); err != nil {
		return err
	}
	cfg := config.Load()
	files := map[string][]byte{}
	files["README.txt"] = []byte("Paquete de soporte. Sin datos personales ni secretos: se pueden revisar antes de enviarlos.\n" +
		"Generado: " + time.Now().UTC().Format(time.RFC3339) + "\n")
	files["version.json"] = mustJSON(map[string]any{"go": runtime.Version(), "os": runtime.GOOS, "arch": runtime.GOARCH,
		"build_date": buildDate, "migrations_in_build": len(postgres.MigrationNames()), "mode": os.Getenv("DEPLOYMENT_MODE")})
	files["config.json"] = mustJSON(redactedConfig())
	files["offline-audit.json"] = mustJSON(onprem.Audit(os.Getenv))

	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	d := &doctor{}
	d.config(cfg)
	if conn := d.database(ctx, cfg); conn != nil {
		defer conn.Close(ctx)
		d.migrations(ctx, conn)
		d.clocks(ctx, conn)
		d.license(ctx, conn)
		files["counts.json"] = mustJSON(aggregateCounts(ctx, conn))
	}
	d.objects(ctx)
	d.runtime(ctx, cfg)
	files["doctor.json"] = mustJSON(d.results)

	sus := sanitize.NewSuspects()
	for _, k := range secretEnvNames() {
		sus.Add(os.Getenv(k))
	}
	for _, p := range logs {
		b, err := redactLogFile(p, *maxLines, sus)
		if err != nil {
			files["logs/"+baseName(p)+".error.txt"] = []byte("no se pudo leer el archivo\n")
			continue
		}
		files["logs/"+baseName(p)] = b
	}
	return writeTarGz(*out, files)
}

type multiFlag []string

func (m *multiFlag) String() string     { return strings.Join(*m, ",") }
func (m *multiFlag) Set(v string) error { *m = append(*m, v); return nil }

func baseName(p string) string {
	if i := strings.LastIndexAny(p, `/\`); i >= 0 {
		p = p[i+1:]
	}
	return strings.ReplaceAll(p, " ", "_")
}

func mustJSON(v any) []byte {
	b, _ := json.MarshalIndent(v, "", "  ")
	return append(b, '\n')
}

// secretEnvName says whether an environment variable can hold a secret or personal value.
var secretName = regexp.MustCompile(`(?i)(SECRET|PASSWORD|PASS|TOKEN|KEY|KEK|DATABASE_URL|REDIS_URL|DSN|SMTP_USER|CLIENT_ID|WEBHOOK|LICENSE|EMAIL|CONTACT)`)

func secretEnvNames() []string {
	var out []string
	for _, kv := range os.Environ() {
		if k, _, ok := strings.Cut(kv, "="); ok && secretName.MatchString(k) {
			out = append(out, k)
		}
	}
	return out
}

// redactedConfig lists the relevant settings: a flag for the ones that can hold a secret, the value for plain switches.
func redactedConfig() map[string]string {
	plainOK := map[string]bool{"DEPLOYMENT_MODE": true, "OFFLINE_MODE": true, "AUTH_ENABLED": true, "SIMULATION": true, "APP_ENV": true,
		"S3_BUCKET": true, "S3_REGION": true, "S3_USE_PATH_STYLE": true, "ALLOWED_PROVIDERS": true, "MODEL_PROVIDER_ORDER": true,
		"PREFER_LOCAL_MODELS": true, "ON_PREM_REGION": true, "PORT": true, "TRIAL_ENABLED": true, "VENDOR_INTEGRATIONS": true,
		"EMBEDDINGS_PROVIDER": true, "EMBEDDINGS_MODEL": true, "LOG_LEVEL": true, "LOG_FORMAT": true}
	out := map[string]string{}
	names := []string{}
	for _, kv := range os.Environ() {
		if k, _, ok := strings.Cut(kv, "="); ok {
			names = append(names, k)
		}
	}
	sort.Strings(names)
	known := regexp.MustCompile(`^(DEPLOYMENT_|OFFLINE_|LICENSE_|S3_|DATABASE_|REDIS_|RUNTIME_|JWT_|AUTH_|ALLOWED_|MODEL_|VLLM_|OLLAMA_|LMSTUDIO_|TGI_|AZURE_OPENAI_|CUSTOM_LLM_|EMBEDDINGS_|SMTP_|SANDBOX_|PREFER_|ON_PREM_|PROVIDER_REGION_|LOCAL_ENDPOINT_|TRUSTED_PROXIES|CONNECTIONS_|PORT|APP_ENV|SIMULATION|VENDOR_|TRIAL_|LOG_)`)
	for _, k := range names {
		if !known.MatchString(k) {
			continue
		}
		v := os.Getenv(k)
		switch {
		case plainOK[k]:
			out[k] = v
		case strings.HasSuffix(k, "_URL") || strings.HasSuffix(k, "_ENDPOINT") || strings.HasSuffix(k, "_HOST"):
			if secretName.MatchString(k) && !strings.HasSuffix(k, "_BASE_URL") && k != "RUNTIME_URL" {
				out[k] = flagOf(v)
			} else if h := onprem.HostOf(v); h != "" {
				out[k] = "host=" + h
			} else {
				out[k] = flagOf(v)
			}
		default:
			out[k] = flagOf(v)
		}
	}
	return out
}

func flagOf(v string) string {
	if strings.TrimSpace(v) == "" {
		return "(vacío)"
	}
	return "(definido)"
}

// aggregateCounts are numbers only: how big the install is, never what is in it.
func aggregateCounts(ctx context.Context, conn *pgx.Conn) map[string]any {
	out := map[string]any{}
	for name, q := range map[string]string{
		"migrations_applied": `SELECT count(*) FROM schema_migrations`,
	} {
		var n int64
		if err := conn.QueryRow(ctx, q).Scan(&n); err == nil {
			out[name] = n
		}
	}
	// Tables under row-level security show 0 to this role unless it owns them; counts are best effort and may be 0.
	for _, t := range []string{"organizations", "agents", "tasks", "audit_logs"} {
		var n int64
		if err := conn.QueryRow(ctx, `SELECT count(*) FROM `+pgx.Identifier{t}.Sanitize()).Scan(&n); err == nil {
			out[t] = n
		}
	}
	return out
}

var (
	emailRe    = regexp.MustCompile(`[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}`)
	ipv4Re     = regexp.MustCompile(`\b(?:\d{1,3}\.){3}\d{1,3}\b`)
	urlCredsRe = regexp.MustCompile(`://[^/\s:@]+:[^@\s]+@`)
	bearerRe   = regexp.MustCompile(`(?i)(bearer|authorization:?)\s+[A-Za-z0-9._\-~+/]+=*`)
	// A log line that carries what people wrote (a prompt, a message body, an answer) is dropped whole.
	contentRe = regexp.MustCompile(`(?i)"(prompt|message|content|text|body|answer|reply|input|output|instructions)"\s*:\s*"`)
)

// RedactLogLine masks secrets and personal data in one log line; ok=false means the line is dropped.
func RedactLogLine(line string, sus *sanitize.Suspects) (string, bool) {
	if contentRe.MatchString(line) {
		return "", false
	}
	line = sanitize.RedactSecrets(line, sus)
	line = sanitize.RedactPII(line)
	line = urlCredsRe.ReplaceAllString(line, "://[REDACTED:credentials]@")
	line = bearerRe.ReplaceAllString(line, "$1 [REDACTED:token]")
	line = emailRe.ReplaceAllString(line, "[REDACTED:email]")
	line = ipv4Re.ReplaceAllString(line, "[REDACTED:ip]")
	return line, true
}

func redactLogFile(path string, maxLines int, sus *sanitize.Suspects) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	var lines []string
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 64<<10), 1<<20)
	for sc.Scan() {
		lines = append(lines, sc.Text())
		if len(lines) > maxLines*2 {
			lines = lines[len(lines)-maxLines:]
		}
	}
	if len(lines) > maxLines {
		lines = lines[len(lines)-maxLines:]
	}
	var b strings.Builder
	dropped := 0
	for _, l := range lines {
		if r, ok := RedactLogLine(l, sus); ok {
			b.WriteString(r)
			b.WriteByte('\n')
		} else {
			dropped++
		}
	}
	fmt.Fprintf(&b, "# %d línea(s) omitidas por contener texto de usuarios\n", dropped)
	return []byte(b.String()), nil
}

func writeTarGz(path string, files map[string][]byte) error {
	if path == "" {
		return errors.New("-out is required")
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	defer f.Close()
	gz := gzip.NewWriter(f)
	tw := tar.NewWriter(gz)
	names := make([]string, 0, len(files))
	for n := range files {
		names = append(names, n)
	}
	sort.Strings(names)
	for _, n := range names {
		if err := tw.WriteHeader(&tar.Header{Name: n, Mode: 0o644, Size: int64(len(files[n])), ModTime: time.Now()}); err != nil {
			return err
		}
		if _, err := tw.Write(files[n]); err != nil {
			return err
		}
	}
	if err := tw.Close(); err != nil {
		return err
	}
	if err := gz.Close(); err != nil {
		return err
	}
	fmt.Println("Paquete de soporte escrito en", path, "(revíselo antes de enviarlo).")
	return nil
}
