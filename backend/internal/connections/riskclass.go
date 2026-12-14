package connections

import (
	"strings"

	"aiworkforce/backend/internal/erpprofiles"
)

// Risk classes of a tool call. Every capability of every provider has one, and the gateway decides who must look at a
// call from the class, never from how much an agent is trusted:
//
//	READ         looks, never changes anything: runs directly.
//	DRAFT        prepares something nobody receives (a draft email): runs directly and the person is told.
//	WRITE        changes something in a system: a person approves it, whatever the autonomy of the agent. The only way
//	             around it is an allowance of the compliance function for that capability in that department.
//	DESTRUCTIVE  cannot be undone or reaches someone outside (delete, payment, send to an external party): a person
//	             approves it every time, whatever the autonomy, the trust level or any allowance.
const (
	ClassRead        = "READ"
	ClassDraft       = "DRAFT"
	ClassWrite       = "WRITE"
	ClassDestructive = "DESTRUCTIVE"
)

// ClassRank orders the classes (an unknown value ranks as WRITE: it fails closed).
func ClassRank(c string) int {
	switch c {
	case ClassRead:
		return 0
	case ClassDraft:
		return 1
	case ClassWrite:
		return 2
	case ClassDestructive:
		return 3
	}
	return 2
}

// NormalizeClass maps any text to a class; an empty or unknown one is WRITE (never silently READ).
func NormalizeClass(c string) string {
	switch strings.ToUpper(strings.TrimSpace(c)) {
	case ClassRead:
		return ClassRead
	case ClassDraft:
		return ClassDraft
	case ClassDestructive:
		return ClassDestructive
	}
	return ClassWrite
}

// RiskClass is the class of the capability. The manifest declares it (risk_class); what a manifest cannot do is make a
// side-effecting capability weaker than the facts say: one that cannot be undone is DESTRUCTIVE, one that changes
// something without declaring a class is WRITE (unknown = WRITE), and one that changes something is never READ.
func (s CapabilitySpec) RiskClass() string {
	declared := ""
	if strings.TrimSpace(s.RiskClassName) != "" {
		declared = NormalizeClass(s.RiskClassName)
	}
	if !s.SideEffects {
		if declared == "" {
			return ClassRead
		}
		return declared // a read-only capability may still be declared stricter
	}
	if s.PerToolClass {
		if declared == "" || declared == ClassRead {
			return ClassWrite
		}
		return declared
	}
	if s.Reversibility == "none" && declared != ClassDraft {
		return ClassDestructive
	}
	if declared == "" || declared == ClassRead {
		return ClassWrite
	}
	return declared
}

// ClassOfCapability returns the class of one capability of the manifest (WRITE for one it does not know).
func (m Manifest) ClassOfCapability(name string) string {
	c, ok := m.Capabilities[name]
	if !ok {
		return ClassWrite
	}
	return c.RiskClass()
}

// strongDestructive words make a tool DESTRUCTIVE wherever they appear in its name; weakDestructive ones only when the
// tool does not open with a reading verb ("get_payment_status" reads, "pay_invoice" does not).
var strongDestructive = wordSet(`delete remove destroy drop purge wipe erase truncate terminate revoke void deprovision
	decommission kill nuke borrar eliminar anular`)

var weakDestructive = wordSet(`pay payment payments transfer wire remit remittance disburse payout refund send notify broadcast
	publish cancel unsubscribe shutdown writeoff pagar transferir enviar publicar cancelar`)

var leadingReads = wordSet(`get list search find read query fetch describe count lookup select show view check summarize
	summarise report browse inspect preview verify export consultar listar buscar obtener leer ver revisar mostrar`)

func wordSet(words string) map[string]bool {
	m := map[string]bool{}
	for _, w := range strings.Fields(words) {
		m[w] = true
	}
	return m
}

// ClassifyMCPTool is the class of ONE tool of a company MCP server, read from the tool and never from what the server
// or the connection says about it: the words of its name, the first word of its description and the ERP profile (the
// strictest reading wins). readApproved is the admin's decision that it only reads; it can lower a tool to READ only
// when nothing in the name or the description says it writes. A tool nobody classified is WRITE.
func ClassifyMCPTool(profile, name, description string, readApproved bool) string {
	toks := erpprofiles.Tokens(name)
	readLead := len(toks) > 0 && leadingReads[toks[0]]
	for _, t := range toks {
		if strongDestructive[t] || (!readLead && weakDestructive[t]) {
			return ClassDestructive
		}
	}
	r := erpprofiles.Classify(profile, name, description)
	switch {
	case r.Kind == erpprofiles.Write:
		if r.Critical && r.Category == "payment" {
			return ClassDestructive // a payment cannot be taken back
		}
		return ClassWrite
	case r.Kind == erpprofiles.Read && readApproved:
		return ClassRead
	case r.Kind == erpprofiles.Unknown && readApproved:
		return ClassRead // neither a read nor a write verb: the admin's approval decides
	}
	return ClassWrite
}

// MCPToolWritesDespiteLabel says a tool marked read-only is DESTRUCTIVE by its own name (delete_, remove_, pay_, send_...
// or a payment of an ERP profile). Neither a server's label nor an admin's mark can make such a tool a read: it can only
// run as an action, and every call of a DESTRUCTIVE action waits for a person. A tool that merely writes (a posting, an
// update) on a server without an ERP profile keeps the admin's decision, as before; with a profile it is refused by the
// profile (erpprofiles.CanBeReadOnly).
func MCPToolWritesDespiteLabel(profile, name, description string) bool {
	return ClassifyMCPTool(profile, name, description, true) == ClassDestructive
}
