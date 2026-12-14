package audit

import (
	"archive/zip"
	"encoding/json"
	"fmt"
	"io"
	"time"
)

// Verification is the tamper-chain result that travels with an export: the check of the organization's whole
// chain (as stored) and the offline check of the exported records themselves.
type Verification struct {
	// Chain is audit.Verify over the full stored chain at export time.
	Chain Report `json:"chain"`
	// Export is VerifyRecords over the exported entries: each hash recomputed, adjacent entries linked. For a
	// filtered export gaps are expected, so only recomputation and adjacent links are checked.
	Export     Report `json:"export"`
	VerifiedAt string `json:"verified_at"`
}

// Document is the JSON form of an export: filters, verification result and the records.
type Document struct {
	GeneratedAt  string            `json:"generated_at"`
	OrgID        string            `json:"org_id"`
	Filters      map[string]string `json:"filters"`
	Entries      int               `json:"entries"`
	Capped       bool              `json:"capped"`
	HashVersion  int               `json:"hash_version"`
	Verification Verification      `json:"verification"`
	Records      []Record          `json:"records,omitempty"`
}

// BuildDocument assembles the document and verifies recs offline (filtered exports are not strict).
func BuildDocument(org string, filters map[string]string, recs []Record, chain Report, capped bool, now time.Time) Document {
	return Document{
		GeneratedAt: FormatTS(now), OrgID: org, Filters: filters, Entries: len(recs), Capped: capped, HashVersion: HashVersion,
		Verification: Verification{Chain: chain, Export: VerifyRecords(recs, false), VerifiedAt: FormatTS(now)},
		Records:      recs,
	}
}

const bundleReadme = `Audit export
============
audit.csv          the entries (seq, ts, actor, action, entity, details, prev_hash, hash).
executions.json    one record per execution of an agent ("execution.recorded" entries): trace id (W3C, the same one the
                   runtime and the connectors received), agent and its production version, hash of the inputs, what it
                   read, its tool calls with the decision, who approved, hash of the output and cost. Each item names the
                   audit entry (seq, hash) it comes from.
sources.json       the sources of every deliverable in the export ("evidence.sources_recorded" entries): files with
                   version and sha256, connector queries, memories and previous tasks; "no_sources": true marks a
                   financial deliverable that read nothing. Each item names the audit entry (seq, hash) it comes from.
verification.json  result of verifying the tamper-evident hash chain when the export was made:
                   "chain" is the whole stored chain, "export" the exported entries recomputed offline.

Each entry commits to the previous one: hash = sha256(canonical JSON of the entry fields + prev_hash).
Any modified, removed or reordered entry breaks the chain from that point on. Keep head_seq/head_hash from
this file outside the system to detect a complete rewrite later (GET /audit/verify?anchor_seq=&anchor_hash=).
`

// SourcesAction is the audit action under which the backend records what a deliverable was built from.
const SourcesAction = "evidence.sources_recorded"

// ExecutionAction is the audit action of the complete record of one execution of an agent.
const ExecutionAction = "execution.recorded"

// ExecutionItem is one execution of the executions file of a bundle.
type ExecutionItem struct {
	TaskID    string          `json:"task_id"`
	RequestID string          `json:"request_id,omitempty"`
	At        string          `json:"at"`
	Record    json.RawMessage `json:"record"`
	// Seq and Hash tie the item to the tamper-evident chain of audit.csv.
	Seq  int64  `json:"audit_seq"`
	Hash string `json:"audit_hash"`
}

// ExecutionsDocument is executions.json: the execution records of the exported entries, in the order of the chain.
type ExecutionsDocument struct {
	OrgID      string          `json:"org_id"`
	Executions []ExecutionItem `json:"executions"`
}

// ExtractExecutions builds the executions file from the exported records (another organization's record is left out).
func ExtractExecutions(org string, recs []Record) ExecutionsDocument {
	out := ExecutionsDocument{OrgID: org, Executions: []ExecutionItem{}}
	for _, r := range recs {
		if r.Action != ExecutionAction || (org != "" && r.OrgID != org) {
			continue
		}
		d := r.Details
		if len(d) == 0 {
			d = json.RawMessage("{}")
		}
		out.Executions = append(out.Executions, ExecutionItem{TaskID: r.EntityID, RequestID: r.RequestID, At: r.TS, Record: d, Seq: r.Seq, Hash: r.Hash})
	}
	return out
}

// DeliverableSources is one deliverable of the sources file of a bundle.
type DeliverableSources struct {
	TaskID    string          `json:"task_id"`
	RequestID string          `json:"request_id,omitempty"`
	At        string          `json:"at"`
	Agent     string          `json:"agent_id,omitempty"`
	Title     string          `json:"title,omitempty"`
	NoSources bool            `json:"no_sources"`
	Sources   json.RawMessage `json:"sources"`
	// Seq and Hash tie the item to the tamper-evident chain of audit.csv.
	Seq  int64  `json:"audit_seq"`
	Hash string `json:"audit_hash"`
}

// SourcesDocument is sources.json: the sources of the deliverables of the exported entries, taken only from them
// (an export is already the entries of one organization), in the order of the chain.
type SourcesDocument struct {
	OrgID        string               `json:"org_id"`
	Deliverables []DeliverableSources `json:"deliverables"`
	WithoutSrc   int                  `json:"without_sources"`
}

// ExtractSources builds the sources file from the exported records. A record of another organization (it should
// never be in the export) is left out.
func ExtractSources(org string, recs []Record) SourcesDocument {
	out := SourcesDocument{OrgID: org, Deliverables: []DeliverableSources{}}
	for _, r := range recs {
		if r.Action != SourcesAction || (org != "" && r.OrgID != org) {
			continue
		}
		var d struct {
			Agent     string          `json:"agent_id"`
			Title     string          `json:"title"`
			NoSources bool            `json:"no_sources"`
			Sources   json.RawMessage `json:"sources"`
		}
		if json.Unmarshal(r.Details, &d) != nil {
			continue
		}
		if len(d.Sources) == 0 || string(d.Sources) == "null" {
			d.Sources = json.RawMessage("[]")
		}
		if d.NoSources {
			out.WithoutSrc++
		}
		out.Deliverables = append(out.Deliverables, DeliverableSources{TaskID: r.EntityID, RequestID: r.RequestID, At: r.TS, Agent: d.Agent,
			Title: d.Title, NoSources: d.NoSources, Sources: d.Sources, Seq: r.Seq, Hash: r.Hash})
	}
	return out
}

// WriteZip writes a self-contained archive: the CSV export, the sources of the deliverables, the verification
// (document without records) and a short README.
func WriteZip(w io.Writer, csvData []byte, doc Document) error {
	zw := zip.NewWriter(w)
	sb, err := json.MarshalIndent(ExtractSources(doc.OrgID, doc.Records), "", "  ")
	if err != nil {
		return err
	}
	eb, err := json.MarshalIndent(ExtractExecutions(doc.OrgID, doc.Records), "", "  ")
	if err != nil {
		return err
	}
	doc.Records = nil
	vb, err := json.MarshalIndent(doc, "", "  ")
	if err != nil {
		return err
	}
	for _, f := range []struct {
		name string
		data []byte
	}{{"audit.csv", csvData}, {"sources.json", sb}, {"executions.json", eb}, {"verification.json", vb}, {"README.txt", []byte(bundleReadme)}} {
		fw, err := zw.CreateHeader(&zip.FileHeader{Name: f.name, Method: zip.Deflate, Modified: time.Now().UTC()})
		if err != nil {
			return fmt.Errorf("zip %s: %w", f.name, err)
		}
		if _, err := fw.Write(f.data); err != nil {
			return err
		}
	}
	return zw.Close()
}
