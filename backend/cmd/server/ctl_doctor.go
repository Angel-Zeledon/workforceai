package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/license"
	"aiworkforce/backend/internal/objstore"
	"aiworkforce/backend/internal/onprem"
)

// runCtlDoctor is the customer IT's one-command health check (docs/onprem/operacion.md):
//
//	server ctl doctor [-json] [-tls host:443,host2:8443] [-disk /var/lib/postgresql,/data] [-min-free-gb 10]
//
// It checks configuration, database, migrations, object storage, runtime and models, TLS certificates, clocks, disk
// and the license, and ends with the offline audit. Exit status 1 when anything FAILS (warnings do not fail). It writes
// nothing except one short probe object (deleted at once) and never prints a secret.
func runCtlDoctor(log *slog.Logger, args []string) error {
	fs := flag.NewFlagSet("doctor", flag.ContinueOnError)
	asJSON := fs.Bool("json", false, "machine readable output")
	tlsHosts := fs.String("tls", "", "comma separated host:port to check the certificate of (default: the https origins of ALLOWED_ORIGINS)")
	disks := fs.String("disk", ".", "comma separated paths whose free space is checked")
	minGB := fs.Float64("min-free-gb", 10, "free space below this is a warning; below a fifth of it, a failure")
	if err := fs.Parse(args); err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	cfg := config.Load()
	d := &doctor{}
	d.config(cfg)
	conn := d.database(ctx, cfg)
	if conn != nil {
		defer conn.Close(ctx)
		d.migrations(ctx, conn)
		d.clocks(ctx, conn)
		d.license(ctx, conn)
	}
	d.objects(ctx)
	d.runtime(ctx, cfg)
	hosts := splitCSV(*tlsHosts)
	if len(hosts) == 0 {
		for _, o := range cfg.AllowedOrigins {
			if strings.HasPrefix(o, "https://") {
				h := onprem.HostOf(o)
				if h != "" && h != "localhost" {
					hosts = append(hosts, h+":443")
				}
			}
		}
	}
	d.tlsCerts(hosts)
	for _, p := range splitCSV(*disks) {
		d.disk(p, *minGB)
	}
	d.offline()
	if *asJSON {
		b, _ := json.MarshalIndent(d.results, "", "  ")
		fmt.Println(string(b))
	} else {
		d.print(os.Stdout)
	}
	if d.failed() {
		return fmt.Errorf("el diagnóstico encontró %d problema(s) que impiden operar", d.count("fail"))
	}
	return nil
}

type checkResult struct {
	Name   string `json:"name"`
	Status string `json:"status"` // ok | warn | fail | skip
	Detail string `json:"detail"`
	Fix    string `json:"fix,omitempty"`
}

type doctor struct{ results []checkResult }

func (d *doctor) add(name, status, detail, fix string) {
	d.results = append(d.results, checkResult{name, status, detail, fix})
}
func (d *doctor) failed() bool { return d.count("fail") > 0 }
func (d *doctor) count(s string) (n int) {
	for _, r := range d.results {
		if r.Status == s {
			n++
		}
	}
	return
}

func (d *doctor) print(w io.Writer) {
	mark := map[string]string{"ok": "[ OK ]", "warn": "[AVISO]", "fail": "[FALLA]", "skip": "[ -- ]"}
	for _, r := range d.results {
		fmt.Fprintf(w, "%s %-28s %s\n", mark[r.Status], r.Name, r.Detail)
		if r.Fix != "" && r.Status != "ok" {
			fmt.Fprintf(w, "         qué hacer: %s\n", r.Fix)
		}
	}
	fmt.Fprintf(w, "\nResumen: %d bien, %d avisos, %d fallas.\n", d.count("ok"), d.count("warn"), d.count("fail"))
}

func (d *doctor) config(cfg config.Config) {
	switch {
	case len(cfg.JWTSecret) < 32:
		d.add("Configuración: secreto de sesión", "fail", "JWT_SECRET falta o tiene menos de 32 caracteres", "genere uno con `openssl rand -hex 32`")
	case !cfg.AuthEnabled:
		d.add("Configuración: autenticación", "fail", "AUTH_ENABLED está apagado: cualquiera podría entrar", "defina AUTH_ENABLED=true")
	default:
		d.add("Configuración: sesión y autenticación", "ok", "JWT_SECRET suficiente, autenticación encendida", "")
	}
	if len(cfg.AllowedOrigins) == 0 {
		d.add("Configuración: orígenes", "warn", "ALLOWED_ORIGINS está vacío", "defina la dirección pública, p. ej. https://ia.suempresa.com")
	}
	if os.Getenv("RUNTIME_TOKEN") == "" {
		d.add("Configuración: RUNTIME_TOKEN", "warn", "las llamadas al runtime no se autentican entre servicios", "defina el mismo RUNTIME_TOKEN en backend y runtime")
	}
	if strings.TrimSpace(os.Getenv("CONNECTIONS_KEK")) == "" {
		d.add("Configuración: bóveda de claves", "warn", "CONNECTIONS_KEK vacío: no se pueden guardar claves de modelo ni conexiones propias", "genere 32 bytes aleatorios en base64 y defínalos (docs/onprem/seguridad.md)")
	}
	if onprem.OnPrem() {
		if strings.TrimSpace(os.Getenv("PLATFORM_LLM_PROVIDER")) == "" {
			d.add("Configuración: modelo por defecto", "warn", "PLATFORM_LLM_PROVIDER vacío: se usaría DeepSeek, que es de la versión alojada",
				"defina el proveedor por defecto de su instalación (p. ej. vllm, ollama, openai, anthropic, azure_openai)")
		}
		for _, k := range []string{"TRIAL_ENABLED", "ONVO_SECRET_KEY", "FREE_PLAN_CAP_USD", "ENABLE_DEMO_RESET"} {
			if v := os.Getenv(k); v != "" && v != "false" {
				d.add("Configuración: "+k, "warn", "es de la versión alojada y se ignora en on-premise", "quítelo del archivo de entorno")
			}
		}
	}
	d.add("Modo de despliegue", "ok", "DEPLOYMENT_MODE="+license.ModeFromEnv(), "")
}

func (d *doctor) database(ctx context.Context, cfg config.Config) *pgx.Conn {
	if cfg.DatabaseURL == "" {
		d.add("Base de datos", "fail", "DATABASE_URL no está definido", "defina la cadena de conexión de PostgreSQL 16")
		return nil
	}
	conn, err := pgx.Connect(ctx, cfg.DatabaseURL)
	if err != nil {
		d.add("Base de datos", "fail", "no se pudo conectar a PostgreSQL ("+shortErr(err)+")", "revise la dirección, el puerto, el usuario y las reglas de red/firewall")
		return nil
	}
	var ver string
	if err := conn.QueryRow(ctx, `SHOW server_version`).Scan(&ver); err != nil {
		d.add("Base de datos", "fail", "conecta pero no responde consultas", "revise permisos del usuario")
		return nil
	}
	major, _ := strconv.Atoi(strings.SplitN(ver, ".", 2)[0])
	if major < 15 {
		d.add("Base de datos", "warn", "PostgreSQL "+ver+" (se prueba con 16)", "actualice a PostgreSQL 16")
	} else {
		d.add("Base de datos", "ok", "PostgreSQL "+ver+" responde", "")
	}
	return conn
}

func (d *doctor) migrations(ctx context.Context, conn *pgx.Conn) {
	want := postgres.MigrationNames()
	rows, err := conn.Query(ctx, `SELECT version FROM schema_migrations`)
	if err != nil {
		d.add("Migraciones", "warn", "aún no hay historial de migraciones (instalación nueva)", "el servidor las aplica al arrancar")
		return
	}
	defer rows.Close()
	have := map[string]bool{}
	for rows.Next() {
		var v string
		_ = rows.Scan(&v)
		have[v] = true
	}
	missing, wantSet := 0, map[string]bool{}
	for _, n := range want {
		wantSet[n] = true
		if !have[n] {
			missing++
		}
	}
	ahead := 0
	for v := range have {
		if !wantSet[v] {
			ahead++
		}
	}
	switch {
	case ahead > 0:
		d.add("Migraciones", "fail", fmt.Sprintf("la base tiene %d migración(es) que esta versión no conoce: la base es más nueva que el programa", ahead),
			"no arranque una versión anterior sobre una base más nueva; restaure el respaldo previo a la actualización (docs/onprem/actualizacion.md)")
	case missing > 0:
		d.add("Migraciones", "warn", fmt.Sprintf("faltan %d migración(es) por aplicar", missing), "arranque el servidor: las aplica en orden, una sola vez")
	default:
		d.add("Migraciones", "ok", fmt.Sprintf("%d aplicadas, al día con esta versión", len(want)), "")
	}
}

func (d *doctor) clocks(ctx context.Context, conn *pgx.Conn) {
	var dbNow time.Time
	if err := conn.QueryRow(ctx, `SELECT now()`).Scan(&dbNow); err != nil {
		return
	}
	skew := time.Since(dbNow)
	if skew < 0 {
		skew = -skew
	}
	switch {
	case skew > 5*time.Minute:
		d.add("Relojes", "fail", fmt.Sprintf("este servidor y la base difieren %s", skew.Round(time.Second)), "sincronice ambos con el NTP de la empresa (chrony/w32time)")
	case skew > 30*time.Second:
		d.add("Relojes", "warn", fmt.Sprintf("este servidor y la base difieren %s", skew.Round(time.Second)), "sincronice con NTP")
	default:
		d.add("Relojes", "ok", "servidor y base sincronizados", "")
	}
	var hw time.Time
	if err := conn.QueryRow(ctx, `SELECT high_water FROM onprem_clock WHERE id = 1`).Scan(&hw); err == nil && hw.Sub(time.Now()) > license.ClockTolerance {
		d.add("Relojes: retroceso", "fail", "el reloj del sistema está atrás del último instante registrado ("+hw.UTC().Format(time.RFC3339)+")", "corrija la hora del servidor: el producto no confía en un reloj que retrocede")
	}
}

func (d *doctor) license(ctx context.Context, conn *pgx.Conn) {
	if license.ModeFromEnv() != license.ModeOnPrem {
		d.add("Licencia", "skip", "instalación alojada: no usa archivo de licencia", "")
		return
	}
	keys, _ := license.VendorKeys()
	if len(keys) == 0 {
		d.add("Licencia", "fail", "este programa no trae ninguna clave pública del proveedor: rechazará toda licencia", "use la compilación entregada por el proveedor")
		return
	}
	var raw string
	if err := conn.QueryRow(ctx, `SELECT raw FROM onprem_license WHERE id = 1`).Scan(&raw); err != nil {
		if p := strings.TrimSpace(os.Getenv("LICENSE_FILE")); p != "" {
			if b, e := os.ReadFile(p); e == nil {
				raw = string(b)
			}
		}
	}
	if raw == "" {
		d.add("Licencia", "fail", "no hay licencia cargada: el producto está en solo lectura", "súbala en Administración › Licencia o con LICENSE_FILE")
		return
	}
	l, err := license.Verify([]byte(raw), keys)
	if err != nil {
		d.add("Licencia", "fail", "la licencia guardada no verifica ("+err.Error()+")", "suba de nuevo el archivo original que le entregó el proveedor")
		return
	}
	now := time.Now().UTC()
	var hw time.Time
	if err := conn.QueryRow(ctx, `SELECT high_water FROM onprem_clock WHERE id = 1`).Scan(&hw); err == nil && hw.After(now) {
		now = hw.UTC()
	}
	st := license.Evaluate(l, now, time.Time{})
	detail := fmt.Sprintf("%s · edición %s · %s", l.Customer, l.Edition, st.State)
	if st.ValidUntil != nil {
		detail += " · vence " + st.ValidUntil.Format("2006-01-02")
	}
	switch st.State {
	case license.StateValid:
		d.add("Licencia", "ok", detail, "")
	case license.StateExpiring, license.StateGrace:
		d.add("Licencia", "warn", detail, "solicite la renovación al proveedor")
	default:
		d.add("Licencia", "fail", detail+" (solo lectura)", "suba la licencia renovada; sus datos no se han tocado")
	}
}

func (d *doctor) objects(ctx context.Context) {
	if os.Getenv("S3_ENDPOINT") == "" {
		d.add("Almacenamiento de archivos", "warn", "S3_ENDPOINT vacío: los archivos se guardan dentro de PostgreSQL (tope de 64 MB por archivo)", "defina un almacenamiento compatible con S3 (MinIO, Ceph, Dell ECS…)")
		return
	}
	s3, err := s3FromEnv()
	if err != nil {
		d.add("Almacenamiento de archivos", "fail", "configuración S3 inválida ("+shortErr(err)+")", "revise S3_ENDPOINT, S3_BUCKET, S3_ACCESS_KEY y S3_SECRET_KEY")
		return
	}
	key := ".doctor/probe-" + fmt.Sprint(time.Now().UnixNano())
	body := []byte("doctor")
	if _, err := s3.Put(ctx, key, bytes.NewReader(body), int64(len(body)), objstore.PutOptions{}); err != nil {
		d.add("Almacenamiento de archivos", "fail", "no se pudo escribir ("+shortErr(err)+")", "revise credenciales, permisos del bucket y que el bucket exista")
		return
	}
	rc, _, err := s3.Get(ctx, key)
	if err == nil {
		got, _ := io.ReadAll(rc)
		rc.Close()
		if !bytes.Equal(got, body) {
			err = fmt.Errorf("contenido distinto")
		}
	}
	_ = s3.Delete(ctx, key)
	if err != nil {
		d.add("Almacenamiento de archivos", "fail", "escribe pero no lee de vuelta ("+shortErr(err)+")", "revise el almacenamiento")
		return
	}
	d.add("Almacenamiento de archivos", "ok", "escritura, lectura y borrado de prueba correctos", "")
}

func (d *doctor) runtime(ctx context.Context, cfg config.Config) {
	url := strings.TrimRight(cfg.RuntimeURL, "/") + "/healthz"
	req, _ := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	cl := &http.Client{Timeout: 8 * time.Second}
	res, err := cl.Do(req)
	if err != nil {
		d.add("Runtime de agentes", "fail", "no responde en "+onprem.HostOf(cfg.RuntimeURL)+" ("+shortErr(err)+")", "revise que el servicio agent-runtime esté arriba y la red")
		return
	}
	defer res.Body.Close()
	var h struct {
		Status     string              `json:"status"`
		Mode       string              `json:"mode"`
		Configured []string            `json:"configured_providers"`
		Warning    string              `json:"warning"`
		Offline    bool                `json:"offline_mode"`
		External   []map[string]string `json:"external_endpoints"`
	}
	_ = json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(&h)
	switch {
	case res.StatusCode != 200:
		d.add("Runtime de agentes", "fail", fmt.Sprintf("responde con error HTTP %d", res.StatusCode), "revise los registros del runtime")
		return
	case h.Mode != "live":
		d.add("Runtime de agentes", "fail", "está en modo simulación: no hay ningún modelo configurado", "configure un modelo (local o con la clave de su proveedor): docs/onprem/modelos.md")
		return
	}
	d.add("Runtime de agentes", "ok", "responde en modo real", "")
	if len(h.Configured) == 0 {
		d.add("Modelos", "fail", "el runtime no tiene ningún proveedor de modelo con credenciales", "defina VLLM_BASE_URL / OLLAMA_BASE_URL… o la clave de su proveedor")
		return
	}
	d.add("Modelos", "ok", "proveedores listos: "+strings.Join(h.Configured, ", "), "")
	if h.Warning != "" {
		d.add("Modelos: aviso del runtime", "warn", "el runtime reporta un aviso", "revise los registros del runtime")
	}
}

func (d *doctor) tlsCerts(hosts []string) {
	if len(hosts) == 0 {
		d.add("Certificados TLS", "skip", "sin direcciones https que revisar (use -tls host:443)", "")
		return
	}
	for _, hp := range hosts {
		if !strings.Contains(hp, ":") {
			hp += ":443"
		}
		conn, err := tls.DialWithDialer(&net.Dialer{Timeout: 6 * time.Second}, "tcp", hp, &tls.Config{MinVersion: tls.VersionTLS12})
		if err != nil {
			d.add("TLS "+hp, "fail", "el certificado no se pudo validar ("+shortErr(err)+")", "instale un certificado de su CA corporativa válido para ese nombre")
			continue
		}
		cert := conn.ConnectionState().PeerCertificates[0]
		conn.Close()
		left := time.Until(cert.NotAfter)
		switch {
		case left < 0:
			d.add("TLS "+hp, "fail", "el certificado venció el "+cert.NotAfter.Format("2006-01-02"), "renueve el certificado")
		case left < 21*24*time.Hour:
			d.add("TLS "+hp, "warn", fmt.Sprintf("vence en %d días (%s)", int(left.Hours()/24), cert.NotAfter.Format("2006-01-02")), "renueve el certificado")
		default:
			d.add("TLS "+hp, "ok", fmt.Sprintf("válido, vence en %d días", int(left.Hours()/24)), "")
		}
	}
}

func (d *doctor) disk(path string, minGB float64) {
	free, total, err := diskFree(path)
	if err != nil {
		d.add("Disco "+path, "skip", "no se pudo medir ("+shortErr(err)+")", "")
		return
	}
	gb := float64(free) / (1 << 30)
	detail := fmt.Sprintf("%.1f GB libres de %.1f GB", gb, float64(total)/(1<<30))
	switch {
	case gb < minGB/5:
		d.add("Disco "+path, "fail", detail, "libere espacio o amplíe el volumen: PostgreSQL se detiene sin espacio")
	case gb < minGB:
		d.add("Disco "+path, "warn", detail, "amplíe el volumen")
	default:
		d.add("Disco "+path, "ok", detail, "")
	}
}

func (d *doctor) offline() {
	r := onprem.Audit(os.Getenv)
	switch {
	case r.OfflineMode && !r.Clean:
		var hs []string
		for _, e := range r.External {
			hs = append(hs, e.Setting+"→"+e.Host)
		}
		d.add("Modo sin conexión", "fail", "OFFLINE_MODE está activo pero hay destinos externos configurados: "+strings.Join(hs, ", "), "quite esos destinos o desactive OFFLINE_MODE")
	case r.OfflineMode:
		d.add("Modo sin conexión", "ok", "activo y sin destinos externos configurados (el runtime se revisa en Administración › Estado)", "")
	case len(r.External) > 0:
		var hs []string
		for _, e := range r.External {
			hs = append(hs, e.Host)
		}
		d.add("Destinos externos", "ok", "este servidor está configurado para llamar a: "+strings.Join(hs, ", "), "")
	default:
		d.add("Destinos externos", "ok", "ninguno configurado: la instalación puede aislarse de internet", "")
	}
}

func shortErr(err error) string {
	s := err.Error()
	if len(s) > 120 {
		s = s[:120] + "…"
	}
	// never print a connection string
	if i := strings.Index(s, "://"); i >= 0 {
		s = s[:i] + "://…"
	}
	return s
}
