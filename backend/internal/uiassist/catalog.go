package uiassist

import "strings"

// Access is what a person needs to open a screen. The server decides; the client's registry is only a menu.
type Access struct {
	// Perm is a permission of internal/auth («approvals:read»); empty = any signed-in person.
	Perm string
	// Funcs: any of these functions of direction (business, platform, compliance, finance) opens it.
	Funcs []string
	// AnyFunc: any function of direction.
	AnyFunc bool
	// Leader: the person leads a department (or is direction).
	Leader bool
}

// Person is who asks. The api layer implements it from the principal and the offices model.
type Person interface {
	Allows(a Access) bool
	// InOffice: the person may enter that department (member, leader of its branch or direction).
	InOffice(office string) bool
}

// Route is a screen of the app that voice may take a person to.
type Route struct {
	ID   string
	Path string // «/departamento/{office}»: {office} is replaced by the office param
	// Names are the ways it is called, in es / en / pt (the fallback understands them without a model).
	Names  []string
	Access Access
	// Params the route accepts besides {office}: they go in the query string («?q=»).
	Params []string
	// OfficeParam: the path needs an office id and the person must be able to enter it.
	OfficeParam bool
}

// Catalog is the closed list of screens. Order matters only for ties.
var Catalog = []Route{
	{ID: "assistant", Path: "/asistente", Names: []string{"asistente", "chat", "assistant", "assistente", "conversacion", "conversation", "conversa", "nueva conversacion", "new chat"}},
	{ID: "pending", Path: "/needs-you", Names: []string{"te necesitan", "pendientes", "lo que espera", "needs you", "waiting for me", "pending", "precisam de voce", "pendencias"}, Access: Access{Perm: "approvals:read"}},
	{ID: "approvals", Path: "/approvals/inbox", Names: []string{"aprobaciones", "bandeja de aprobaciones", "approvals", "approval inbox", "aprovacoes"}, Access: Access{Perm: "approvals:read"}},
	{ID: "requests", Path: "/pedidos", Names: []string{"pedidos", "pedidos entre departamentos", "solicitudes", "requests", "cross department requests", "pedidos entre departamentos"}, Access: Access{Perm: "requests:read"}},
	{ID: "office", Path: "/", Names: []string{"oficina", "inicio", "office", "home", "escritorio", "oficina 3d", "inicio"}, Access: Access{Perm: "agents:read"}},
	{ID: "chats", Path: "/chats", Names: []string{"chats", "conversaciones", "conversations", "conversas"}, Access: Access{Perm: "conversations:read"}},
	{ID: "projects", Path: "/projects", Names: []string{"proyectos", "projects", "projetos"}, Access: Access{Perm: "tasks:read"}},
	{ID: "people", Path: "/personas", Names: []string{"personas", "mi gente", "equipo", "people", "my team", "pessoas", "equipe"}, Access: Access{Perm: "members:read"}},
	{ID: "offices", Path: "/offices", Names: []string{"oficinas", "departamentos", "organigrama", "offices", "departments", "org chart", "escritorios"}, Access: Access{Perm: "agents:read"}},
	{ID: "agents", Path: "/agents", Names: []string{"agentes", "directorio de agentes", "agents", "agent directory", "agentes de ia"}, Access: Access{Perm: "agents:read"}},
	{ID: "create-agent", Path: "/crear-agente", Names: []string{"crear agente", "nuevo agente", "constructor de agentes", "create agent", "new agent", "agent builder", "criar agente", "novo agente"}, Access: Access{Perm: "agents:write"}},
	{ID: "goals", Path: "/goals", Names: []string{"metas", "objetivos", "goals", "objectives", "objetivos de la empresa"}, Access: Access{Perm: "tasks:read"}},
	{ID: "customers", Path: "/clients", Names: []string{"clientes", "customers", "clients"}, Access: Access{Perm: "tasks:read"}},
	{ID: "files", Path: "/files", Names: []string{"archivos", "documentos", "files", "drive", "arquivos", "mis archivos"}, Access: Access{Perm: "files:read"}},
	{ID: "meetings", Path: "/meetings", Names: []string{"reuniones", "meetings", "reunioes"}, Access: Access{Perm: "tasks:read"}},
	{ID: "skills", Path: "/skills", Names: []string{"habilidades", "skills", "competencias", "habilidades de los agentes"}, Access: Access{Perm: "skills:read"}},
	{ID: "catalog", Path: "/catalogo", Names: []string{"catalogo", "catalogo de agentes", "catalog", "agent catalog", "catalogo de agentes"}, Access: Access{Perm: "agents:read"}},
	{ID: "connections", Path: "/connections", Names: []string{"conexiones", "integraciones", "connections", "integrations", "conexoes", "integracoes"}, Access: Access{Perm: "connections:read"}},
	{ID: "settings", Path: "/settings", Names: []string{"ajustes", "configuracion", "preferencias", "settings", "preferences", "ajustes de la cuenta", "configuracoes"}},
	{ID: "tasks", Path: "/tareas", Names: []string{"mis tareas", "tareas programadas", "tareas", "scheduled tasks", "my tasks", "tarefas", "tarefas agendadas"}, Access: Access{Perm: "requests:create"}},
	{ID: "library", Path: "/biblioteca", Names: []string{"biblioteca", "pedidos guiados", "pedidos listos", "library", "guided requests", "request library", "biblioteca de pedidos"}, Access: Access{Perm: "requests:read"}},
	{ID: "documents", Path: "/documentos", Names: []string{"documentos de la oficina", "documents", "office documents"}, Access: Access{Perm: "files:read"}},
	{ID: "extractions", Path: "/extracciones", Names: []string{"extracciones", "carpetas vigiladas", "extractions", "watched folders"}, Access: Access{Perm: "files:read"}},
	{ID: "traces", Path: "/trazas", Names: []string{"trazas", "traza", "que hicieron los agentes", "traces", "activity trace", "rastros"}, Access: Access{Perm: "activity:read"}},
	{ID: "mydept", Path: "/departamento", Names: []string{"mi departamento", "departamento", "mi oficina", "my department", "department", "meu departamento"}, Access: Access{Leader: true}},
	{ID: "dept", Path: "/departamento/{office}", Names: []string{"departamento de", "department of", "departamento da"}, Access: Access{Leader: true}, OfficeParam: true},
	{ID: "dept-files", Path: "/d/{office}", Names: []string{"archivos del departamento", "department files", "arquivos do departamento"}, OfficeParam: true, Access: Access{Perm: "files:read"}},
	{ID: "company", Path: "/empresa", Names: []string{"empresa", "la empresa", "company", "direccion", "mi empresa", "empresa toda"}, Access: Access{AnyFunc: true}},
	{ID: "direction", Path: "/direccion", Names: []string{"direccion", "panel de direccion", "direction", "executive", "diretoria"}, Access: Access{AnyFunc: true}},
	{ID: "developers", Path: "/desarrolladores", Names: []string{"desarrolladores", "api", "developers", "api publica", "desenvolvedores"}, Access: Access{Funcs: []string{"platform"}}},
	{ID: "legal-hr", Path: "/juridico-rrhh", Names: []string{"juridico", "recursos humanos", "rrhh", "legal", "hr", "juridico y rrhh", "rh"}, Access: Access{AnyFunc: true}},
}

var byID = func() map[string]Route {
	m := make(map[string]Route, len(Catalog))
	for _, r := range Catalog {
		m[r.ID] = r
	}
	return m
}()

// RouteByID returns a route of the catalog.
func RouteByID(id string) (Route, bool) { r, ok := byID[id]; return r, ok }

// RouteIDs lists the ids of the catalog (the registry coverage test of the screen reads this through the api).
func RouteIDs() []string {
	out := make([]string, 0, len(Catalog))
	for _, r := range Catalog {
		out = append(out, r.ID)
	}
	return out
}

// pathFor builds the URL of a route from its params; the office param is required when the path has one.
func pathFor(r Route, params map[string]string) (string, error) {
	p := r.Path
	if r.OfficeParam {
		office := strings.TrimSpace(params["office"])
		if !safeParam(office) {
			return "", ErrMissingParam
		}
		p = strings.ReplaceAll(p, "{office}", office)
	}
	q := ""
	for _, k := range r.Params {
		if v := strings.TrimSpace(params[k]); v != "" {
			if !safeParam(v) {
				return "", ErrBadParam
			}
			if q == "" {
				q = "?"
			} else {
				q += "&"
			}
			q += k + "=" + v
		}
	}
	return p + q, nil
}

func safeParam(v string) bool {
	if v == "" || len([]rune(v)) > 80 {
		return false
	}
	for _, c := range v {
		switch {
		case c >= 'a' && c <= 'z', c >= 'A' && c <= 'Z', c >= '0' && c <= '9', c == '-', c == '_', c == '.', c == ' ':
		default:
			return false
		}
	}
	return true
}
