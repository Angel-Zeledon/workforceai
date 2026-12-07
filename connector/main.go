// Command connector is the small program a company's IT team runs INSIDE its network so that the platform's agents can
// use MCP servers that are not reachable from the internet. It opens one outbound connection (port 443) to the platform
// and relays MCP requests only to the addresses written in its own file. No inbound port is opened.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log"
	"net"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

const usage = `Conector de la red interna

Uso:
  connector enrol --server https://TU-PLATAFORMA/api/v1 --token TOKEN [--allow URL ...]
        Une este equipo a tu cuenta con el codigo de un solo uso que da la plataforma.
  connector allow add URL      Permite una direccion MCP interna (por ejemplo http://erp.interno:8080/mcp)
  connector allow remove URL   Quita una direccion
  connector allow list         Muestra las direcciones permitidas
  connector check              Comprueba que este equipo alcanza las direcciones permitidas
  connector run                Mantiene el enlace con la plataforma (dejalo como servicio)
  connector systemd            Escribe un archivo de servicio para Linux (systemd)
  connector version

Opciones comunes:
  --config RUTA   archivo de configuracion (por defecto connector.json junto al programa)
`

func main() {
	if len(os.Args) < 2 {
		fmt.Print(usage)
		os.Exit(2)
	}
	cmd, args := os.Args[1], os.Args[2:]
	var err error
	switch cmd {
	case "enrol", "enroll":
		err = cmdEnrol(args)
	case "allow":
		err = cmdAllow(args)
	case "check":
		err = cmdCheck(args)
	case "run":
		err = cmdRun(args)
	case "systemd":
		err = cmdSystemd(args)
	case "version", "--version", "-v":
		fmt.Println(Version)
	case "help", "--help", "-h":
		fmt.Print(usage)
	default:
		fmt.Print(usage)
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "Error:", err)
		os.Exit(1)
	}
}

func defaultConfig() string {
	if exe, err := os.Executable(); err == nil {
		return filepath.Join(filepath.Dir(exe), "connector.json")
	}
	return "connector.json"
}

type multi []string

func (m *multi) String() string     { return strings.Join(*m, ",") }
func (m *multi) Set(v string) error { *m = append(*m, v); return nil }

func cmdEnrol(args []string) error {
	fs := flag.NewFlagSet("enrol", flag.ContinueOnError)
	server := fs.String("server", "", "address of the platform")
	token := fs.String("token", "", "one-time enrolment token")
	cfgPath := fs.String("config", defaultConfig(), "config file")
	insecure := fs.Bool("insecure-http", false, "lab only: allow a plain http platform address")
	var allow multi
	fs.Var(&allow, "allow", "internal MCP address to allow (repeatable)")
	if err := fs.Parse(args); err != nil {
		return err
	}
	if *server == "" || *token == "" {
		return errors.New("--server and --token are required")
	}
	cfg := Config{Server: strings.TrimRight(*server, "/"), InsecureHTTP: *insecure}
	if old, err := loadConfig(*cfgPath); err == nil {
		cfg.Allow = old.Allow // enrolling again keeps what IT already allowed
	}
	for _, a := range allow {
		if err := cfg.addAllow(a); err != nil {
			return err
		}
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	id, cred, err := enrol(ctx, cfg.Server, *token, cfg.InsecureHTTP)
	if err != nil {
		return err
	}
	cfg.ConnectorID, cfg.Credential = id, cred
	if err := saveConfig(*cfgPath, cfg); err != nil {
		return fmt.Errorf("enrolled, but the file %s could not be written: %w", *cfgPath, err)
	}
	fmt.Println("Listo: este equipo quedo unido a tu cuenta.")
	fmt.Println("Archivo:", *cfgPath, "(guarda el codigo de acceso: solo el administrador del equipo debe leerlo)")
	if len(cfg.Allow) == 0 {
		fmt.Println("Siguiente paso: connector allow add http://tu-servidor-mcp:puerto/ruta")
	}
	fmt.Println("Para dejarlo funcionando: connector run")
	return nil
}

func cmdAllow(args []string) error {
	fs := flag.NewFlagSet("allow", flag.ContinueOnError)
	cfgPath := fs.String("config", defaultConfig(), "config file")
	// the sub-command comes first, then the address; flags may come anywhere
	var pos []string
	rest := args
	for len(rest) > 0 {
		if err := fs.Parse(rest); err != nil {
			return err
		}
		if fs.NArg() == 0 {
			break
		}
		pos = append(pos, fs.Arg(0))
		rest = fs.Args()[1:]
	}
	if len(pos) == 0 {
		return errors.New("use: connector allow add|remove|list [URL]")
	}
	cfg, err := loadConfig(*cfgPath)
	if err != nil {
		if errors.Is(err, errNoConfig) {
			return errors.New("this computer is not enrolled yet: run connector enrol first")
		}
		return err
	}
	switch pos[0] {
	case "list":
		if len(cfg.Allow) == 0 {
			fmt.Println("(ninguna direccion permitida: el conector no enviara nada a la red interna)")
		}
		for _, a := range cfg.Allow {
			fmt.Println(a)
		}
		return nil
	case "add", "remove":
		if len(pos) < 2 {
			return errors.New("an address is missing")
		}
		if pos[0] == "add" {
			if err := cfg.addAllow(pos[1]); err != nil {
				return err
			}
		} else if !cfg.removeAllow(pos[1]) {
			return errors.New("that address was not in the list")
		}
		if err := saveConfig(*cfgPath, cfg); err != nil {
			return err
		}
		fmt.Println("Guardado. Si el conector ya esta corriendo, reinicialo para que lo tome.")
		return nil
	}
	return errors.New("use: connector allow add|remove|list [URL]")
}

func cmdCheck(args []string) error {
	fs := flag.NewFlagSet("check", flag.ContinueOnError)
	cfgPath := fs.String("config", defaultConfig(), "config file")
	if err := fs.Parse(args); err != nil {
		return err
	}
	cfg, err := loadConfig(*cfgPath)
	if err != nil {
		return err
	}
	bad := 0
	for _, a := range cfg.Allow {
		n, _ := normURL(a)
		host := hostOf(n)
		if u, err := url.Parse(n); err == nil && u.Port() == "" {
			port := "80"
			if u.Scheme == "https" {
				port = "443"
			}
			host = net.JoinHostPort(u.Hostname(), port)
		}
		c, err := net.DialTimeout("tcp", host, 5*time.Second)
		if err != nil {
			fmt.Printf("NO  %s  (no se puede abrir la conexion desde este equipo)\n", a)
			bad++
			continue
		}
		c.Close()
		fmt.Printf("SI  %s\n", a)
	}
	if len(cfg.Allow) == 0 {
		fmt.Println("No hay direcciones permitidas todavia: connector allow add URL")
	}
	if bad > 0 {
		return fmt.Errorf("%d direccion(es) no se alcanzan", bad)
	}
	return nil
}

func cmdRun(args []string) error {
	fs := flag.NewFlagSet("run", flag.ContinueOnError)
	cfgPath := fs.String("config", defaultConfig(), "config file")
	if err := fs.Parse(args); err != nil {
		return err
	}
	cfg, err := loadConfig(*cfgPath)
	if err != nil {
		if errors.Is(err, errNoConfig) {
			return errors.New("this computer is not enrolled yet: run connector enrol first")
		}
		return err
	}
	if cfg.Credential == "" {
		return errors.New("the file has no credential: run connector enrol again")
	}
	if len(cfg.Allow) == 0 {
		fmt.Fprintln(os.Stderr, "Aviso: no hay direcciones permitidas; el conector se une pero no enviara nada (connector allow add URL).")
	}
	l := &Link{ConfigPath: *cfgPath, Cfg: cfg, Log: log.New(os.Stdout, "", log.LstdFlags)}
	l.Relayer = NewRelayer(func(u string) bool { return l.Cfg.allowed(u) })
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	return l.Run(ctx)
}

func cmdSystemd(args []string) error {
	fs := flag.NewFlagSet("systemd", flag.ContinueOnError)
	cfgPath := fs.String("config", defaultConfig(), "config file")
	if err := fs.Parse(args); err != nil {
		return err
	}
	exe, _ := os.Executable()
	fmt.Printf(`[Unit]
Description=Conector de la red interna
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=%s run --config %s
Restart=always
RestartSec=5
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
`, exe, *cfgPath)
	return nil
}
