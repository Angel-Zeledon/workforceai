package audit

import (
	"archive/zip"
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"sort"
	"strings"
	"time"
)

// The auditor's pack of a period: everything an external auditor asks for, taken only from the tamper-evident chain
// (so nothing in it can be written by hand), with the hash of every file and the head of the chain in a manifest.
// The manifest's own hash is then written into the chain ("period.pack_generated"): whoever holds the pack can prove
// it is the one that was issued, and that nothing was added or removed later.

// PackAction is the audit action under which the issue of a pack is recorded.
const PackAction = "period.pack_generated"

// Audit actions the pack reads. They are written by the approvals, the segregation of duties and the three-way match.
var (
	approvalActions  = []string{"approval.approved", "approval.rejected", "approval.partial", "approval.escalated", "approval.auto_approved"}
	sodActions       = []string{"approval.incompatible_duty", "approval.self_approved_no_other", "approval.decision_refused", "p2p.exception_refused"}
	matchActions     = []string{"p2p.match_blocked", "p2p.exception_approved", "p2p.exception_refused"}
	reopeningActions = []string{"period.closed", "period.reopened", "period.reopen_refused", "period.entry_blocked"}
	preparedActions  = []string{"p2p.invoice_registered", SourcesAction, ExecutionAction, "authority.imported", "authority.rates_changed", "p2p.tolerances_changed"}
)

// PackItem is one audit entry as the pack shows it: what happened, who, when, and the entry of the chain it comes from.
type PackItem struct {
	At       string          `json:"at"`
	Actor    string          `json:"actor"`
	Action   string          `json:"action"`
	Entity   string          `json:"entity"`
	EntityID string          `json:"entity_id"`
	Details  json.RawMessage `json:"details,omitempty"`
	Seq      int64           `json:"audit_seq"`
	Hash     string          `json:"audit_hash"`
}

// PackPerson is one person and what they did in the period.
type PackPerson struct {
	Actor   string         `json:"actor"`
	Actions map[string]int `json:"actions"`
}

// PackManifest lists every file with its hash and the chain head at the moment of issue.
type PackManifest struct {
	OrgID       string            `json:"org_id"`
	Period      string            `json:"period"`
	From        string            `json:"from"`
	To          string            `json:"to"`
	GeneratedAt string            `json:"generated_at"`
	GeneratedBy string            `json:"generated_by"`
	Files       map[string]string `json:"files"` // name -> sha256
	ChainOK     bool              `json:"chain_ok"`
	HeadSeq     int64             `json:"head_seq"`
	HeadHash    string            `json:"head_hash"`
	Counts      map[string]int    `json:"counts"`
	// KeyFingerprint and PublicKey say which key signed manifest.sig ("" = the pack is not signed with a key).
	KeyFingerprint string `json:"key_fingerprint,omitempty"`
	PublicKey      string `json:"public_key,omitempty"`
}

// PackSum is the digest the chain records for a pack: sha256 of the canonical manifest.
func PackSum(m PackManifest) string {
	b, _ := json.Marshal(m)
	h := sha256.Sum256(b)
	return hex.EncodeToString(h[:])
}

func items(org string, recs []Record, actions []string) []PackItem {
	want := map[string]bool{}
	for _, a := range actions {
		want[a] = true
	}
	out := []PackItem{}
	for _, r := range recs {
		if !want[r.Action] || (org != "" && r.OrgID != org) {
			continue
		}
		out = append(out, PackItem{At: r.TS, Actor: r.Actor, Action: r.Action, Entity: r.Entity, EntityID: r.EntityID, Details: r.Details, Seq: r.Seq, Hash: r.Hash})
	}
	return out
}

func people(its []PackItem) []PackPerson {
	by := map[string]map[string]int{}
	for _, i := range its {
		if by[i.Actor] == nil {
			by[i.Actor] = map[string]int{}
		}
		by[i.Actor][i.Action]++
	}
	out := make([]PackPerson, 0, len(by))
	for a, m := range by {
		out = append(out, PackPerson{Actor: a, Actions: m})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Actor < out[j].Actor })
	return out
}

// PackInput is what the pack is made of: the records of the period (and only them), the verification of the chain
// and, optionally, files the caller adds (for example the match reports) which also go through the manifest.
type PackInput struct {
	Org, Period, By string
	From, To        time.Time
	Records         []Record
	Chain           Report
	Capped          bool
	Extra           map[string][]byte
	Now             time.Time
	// Sign (optional) signs the exact bytes of manifest.json with the company's evidence key and returns the public key
	// (base64) and its fingerprint; the signature goes to manifest.sig.
	Sign func(manifest []byte) (sigB64, pubB64, fingerprint string, err error)
}

const packReadme = `Paquete para el auditor
=======================
preparacion.json     quien preparo: por persona, que acciones hizo en el periodo (facturas registradas, evidencias,
                     ejecuciones de agentes, cambios de la matriz de autoridad y de tolerancias).
aprobaciones.json    quien reviso y aprobo: cada decision, con quien la pidio y quienes aprobaron.
evidencia.json       fuentes de cada entregable: archivos con version y sha256, consultas, memorias.
ejecuciones.json     registro de cada ejecucion de un agente.
excepciones_sod.json excepciones de segregacion de funciones: quien tenia una funcion incompatible y que paso.
excepciones_3way.json facturas bloqueadas por la conciliacion de tres vias, quien las libero y con que nota.
reaperturas.json     cierres, reaperturas (con motivo) e intentos rechazados del periodo.
audit.csv            todas las entradas del periodo, encadenadas.
verification.json    verificacion de la cadena a la fecha de emision.
manifest.json        sha256 de cada archivo y cabeza de la cadena. Su huella queda escrita en la cadena de auditoria
                     ("period.pack_generated"): quien tenga este paquete puede comprobar que es el emitido.
`

// WritePeriodPack writes the zip and returns the manifest.
func WritePeriodPack(w io.Writer, in PackInput) (PackManifest, error) {
	recs := in.Records
	files := map[string][]byte{}
	put := func(name string, v any) error {
		b, err := json.MarshalIndent(v, "", "  ")
		if err != nil {
			return err
		}
		files[name] = b
		return nil
	}
	prepared := items(in.Org, recs, preparedActions)
	approvals := items(in.Org, recs, approvalActions)
	sod := items(in.Org, recs, sodActions)
	match := items(in.Org, recs, matchActions)
	reopen := items(in.Org, recs, reopeningActions)
	for _, e := range []struct {
		name string
		v    any
	}{
		{"preparacion.json", map[string]any{"period": in.Period, "people": people(prepared), "items": prepared}},
		{"aprobaciones.json", map[string]any{"period": in.Period, "people": people(approvals), "items": approvals}},
		{"evidencia.json", ExtractSources(in.Org, recs)},
		{"ejecuciones.json", ExtractExecutions(in.Org, recs)},
		{"excepciones_sod.json", map[string]any{"period": in.Period, "items": sod}},
		{"excepciones_3way.json", map[string]any{"period": in.Period, "items": match}},
		{"reaperturas.json", map[string]any{"period": in.Period, "items": reopen}},
	} {
		if err := put(e.name, e.v); err != nil {
			return PackManifest{}, err
		}
	}
	var csvBuf bytes.Buffer
	cw := NewCSVWriter(&csvBuf)
	for _, r := range recs {
		e, err := FromRecord(r)
		if err != nil {
			return PackManifest{}, err
		}
		if err := cw.Write(e); err != nil {
			return PackManifest{}, err
		}
	}
	if err := cw.Flush(); err != nil {
		return PackManifest{}, err
	}
	files["audit.csv"] = csvBuf.Bytes()
	doc := BuildDocument(in.Org, map[string]string{"period": in.Period}, recs, in.Chain, in.Capped, in.Now)
	doc.Records = nil
	if err := put("verification.json", doc); err != nil {
		return PackManifest{}, err
	}
	for k, v := range in.Extra {
		files[k] = v
	}
	files["README.txt"] = []byte(packReadme)

	m := PackManifest{OrgID: in.Org, Period: in.Period, From: FormatTS(in.From), To: FormatTS(in.To), GeneratedAt: FormatTS(in.Now), GeneratedBy: in.By,
		Files: map[string]string{}, ChainOK: in.Chain.OK, HeadSeq: in.Chain.HeadSeq, HeadHash: in.Chain.HeadHash,
		Counts: map[string]int{"entries": len(recs), "approvals": len(approvals), "sod_exceptions": len(sod), "match_exceptions": len(match), "reopenings": len(reopen)}}
	names := make([]string, 0, len(files))
	for n, b := range files {
		h := sha256.Sum256(b)
		m.Files[n] = hex.EncodeToString(h[:])
		names = append(names, n)
	}
	sort.Strings(names)
	var sigB64 string
	if in.Sign != nil {
		// the key goes into the manifest first: the signature covers it
		var perr error
		_, m.PublicKey, m.KeyFingerprint, perr = in.Sign(nil)
		if perr != nil {
			return m, perr
		}
	}
	mb, err := json.MarshalIndent(m, "", "  ")
	if err != nil {
		return m, err
	}
	if in.Sign != nil {
		var perr error
		if sigB64, _, _, perr = in.Sign(mb); perr != nil {
			return m, perr
		}
	}
	zw := zip.NewWriter(w)
	write := func(name string, data []byte) error {
		fw, err := zw.CreateHeader(&zip.FileHeader{Name: name, Method: zip.Deflate, Modified: in.Now.UTC()})
		if err != nil {
			return fmt.Errorf("zip %s: %w", name, err)
		}
		_, err = fw.Write(data)
		return err
	}
	for _, n := range names {
		if err := write(n, files[n]); err != nil {
			return m, err
		}
	}
	if err := write("manifest.json", mb); err != nil {
		return m, err
	}
	if sigB64 != "" {
		if err := write("manifest.sig", []byte(sigB64+"\n")); err != nil {
			return m, err
		}
	}
	return m, zw.Close()
}

// VerifyPack checks a pack the way an auditor would: every file against the manifest, and returns the manifest
// (whose PackSum must be found in the chain). It reports each file that was changed, added or removed.
func VerifyPack(zipBytes []byte) (PackManifest, []string, error) {
	var m PackManifest
	zr, err := zip.NewReader(bytes.NewReader(zipBytes), int64(len(zipBytes)))
	if err != nil {
		return m, nil, err
	}
	got := map[string]string{}
	var manifestBytes, sigBytes []byte
	for _, f := range zr.File {
		rc, err := f.Open()
		if err != nil {
			return m, nil, err
		}
		b, err := io.ReadAll(io.LimitReader(rc, 256<<20))
		rc.Close()
		if err != nil {
			return m, nil, err
		}
		if f.Name == "manifest.json" {
			if err := json.Unmarshal(b, &m); err != nil {
				return m, nil, err
			}
			manifestBytes = b
			continue
		}
		if f.Name == "manifest.sig" {
			sigBytes = b
			continue
		}
		h := sha256.Sum256(b)
		got[f.Name] = hex.EncodeToString(h[:])
	}
	if m.Files == nil {
		return m, nil, fmt.Errorf("audit: pack without manifest")
	}
	var bad []string
	if m.PublicKey != "" {
		pub, e1 := base64.StdEncoding.DecodeString(m.PublicKey)
		sig, e2 := base64.StdEncoding.DecodeString(strings.TrimSpace(string(sigBytes)))
		if e1 != nil || e2 != nil || len(pub) != ed25519.PublicKeySize || !ed25519.Verify(pub, manifestBytes, sig) {
			bad = append(bad, "manifest.sig: la firma no es válida")
		}
	}
	for n, h := range m.Files {
		if got[n] == "" {
			bad = append(bad, n+": falta")
		} else if got[n] != h {
			bad = append(bad, n+": modificado")
		}
	}
	for n := range got {
		if _, ok := m.Files[n]; !ok {
			bad = append(bad, n+": añadido")
		}
	}
	sort.Strings(bad)
	return m, bad, nil
}

// PeriodRange turns «2026-11», «2026-Q4» or «2026» into [from, to).
func PeriodRange(p string) (time.Time, time.Time, bool) {
	p = strings.ToUpper(strings.TrimSpace(p))
	if t, err := time.Parse("2006-01", p); err == nil {
		return t, t.AddDate(0, 1, 0), true
	}
	if t, err := time.Parse("2006", p); err == nil {
		return t, t.AddDate(1, 0, 0), true
	}
	if len(p) == 7 && p[4] == '-' && p[5] == 'Q' && p[6] >= '1' && p[6] <= '4' {
		if t, err := time.Parse("2006", p[:4]); err == nil {
			return t.AddDate(0, int(p[6]-'1')*3, 0), t.AddDate(0, int(p[6]-'1')*3+3, 0), true
		}
	}
	return time.Time{}, time.Time{}, false
}
