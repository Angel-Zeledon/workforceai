package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"errors"
	"io"
	"strings"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/dataguard"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/extractions"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/mytasks"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/triggers"
	"aiworkforce/backend/internal/uiassist"
	"aiworkforce/backend/internal/voice"
)

// officeStillBelongs says whether a person still belongs to a department: a member, or one who leads it (everybody
// belongs to General while they are in the company). With authentication off (the open demo) there are no people to lose.
func officeStillBelongs(authOn bool, of *offices.Service) func(ctx context.Context, org, user, office string) bool {
	return func(ctx context.Context, org, user, office string) bool {
		if !authOn {
			return true
		}
		m, err := of.Model(ctx, org)
		if err != nil {
			return false // fail closed: unreadable = nobody runs
		}
		if m.IsMember(user, office) {
			return true
		}
		_, ok := m.Person(user)
		return ok && office != offices.GeneralID && m.IsLead(user, office)
	}
}

type myTaskPeople struct {
	belongs func(ctx context.Context, org, user, office string) bool
}

func (p myTaskPeople) Active(ctx context.Context, org, user, office string) bool {
	return p.belongs(ctx, org, user, office)
}

// wireMyTasks builds the scheduled tasks of a person on top of the triggers service: same schedules, same safety checks.
func wireMyTasks(cfg config.Config, pg *postgres.Store, rec *application.Recorder, tr *triggers.Service, agents triggers.Team, of *offices.Service, dr *drive.Service) *mytasks.Service {
	if tr == nil || of == nil {
		return nil
	}
	var st mytasks.Store = mytasks.NewMemStore()
	if pg != nil {
		st = pg.MyTasks()
	}
	svc := mytasks.New(mytasks.Config{Store: st, Firer: tr, People: myTaskPeople{officeStillBelongs(cfg.AuthEnabled, of)}, Agents: agents,
		FolderWritable: func(ctx context.Context, org, user, path string) bool {
			return dr != nil && dr.PersonAccess(application.WithOrg(ctx, org), user, path) == drive.AccessEdit
		},
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "my_task", EntityID: id, Details: d})
		}})
	tr.AddScheduler(svc.FireDue)
	return svc
}

// extractionFiles reads the text of a file of the drive as pages (a form feed separates the pages of a PDF).
type extractionFiles struct{ dr *drive.Service }

func (e extractionFiles) Text(ctx context.Context, org, fileID string, version int) (extractions.Document, error) {
	ctx = application.WithOrg(ctx, org)
	f, err := e.dr.GetFile(ctx, fileID)
	if err != nil {
		return extractions.Document{}, err
	}
	var sb strings.Builder
	for off := 0; sb.Len() < extractions.MaxFileChars; {
		r, err := e.dr.ReadText(ctx, f, version, off, drive.MaxReadChars)
		if err != nil {
			return extractions.Document{}, err
		}
		sb.WriteString(r.Text)
		if !r.More {
			break
		}
		off = r.NextStart
	}
	return extractions.Document{Path: f.Path, Pages: strings.Split(sb.String(), "\f")}, nil
}

// extractionIO reads and writes the .xlsx of a department with the drive's own versioning (the system is the author).
type extractionIO struct{ dr *drive.Service }

func (e extractionIO) Read(ctx context.Context, org, path string) ([]byte, bool, error) {
	ctx = application.WithOrg(ctx, org)
	f, err := e.dr.FileByPath(ctx, path)
	if err != nil {
		if err == domain.ErrNotFound || strings.Contains(err.Error(), "not found") {
			return nil, false, nil
		}
		return nil, false, err
	}
	rc, _, err := e.dr.Open(ctx, f, 0)
	if err != nil {
		return nil, false, err
	}
	defer rc.Close()
	b, err := io.ReadAll(io.LimitReader(rc, 20<<20))
	return b, true, err
}

func (e extractionIO) Write(ctx context.Context, org, path string, data []byte, message string) error {
	_, err := e.dr.Write(application.WithOrg(ctx, org), drive.System(), drive.WriteInput{Path: path, Data: data, Message: message, Source: "extraction"})
	return err
}

// wireExtractions builds the watched-folder extractions: the drive's version hook queues each new file and the scheduler of
// the triggers works the queue in small batches.
func wireExtractions(cfg config.Config, pg *postgres.Store, rec *application.Recorder, tr *triggers.Service, cw connWiring, guard *dataguard.Service,
	budget triggers.Budget, dir triggers.Directory, dr *drive.Service, orch *application.Orchestrator) *extractions.Service {
	if dr == nil || tr == nil {
		return nil
	}
	var st extractions.Store = extractions.NewMemStore()
	if pg != nil {
		st = pg.Extractions()
	}
	reader := extractionReader(orch, cw)
	svc := extractions.New(extractions.Config{Store: st, Files: extractionFiles{dr}, Extractor: reader,
		Sheet: extractions.XLSXSheet{IO: extractionIO{dr}}, Directory: dir, Budget: budget,
		Gate: func(ctx context.Context, org string) error {
			if cw.ctl == nil {
				return nil
			}
			s, err := cw.ctl.State(ctx, org)
			if err != nil || s.KillSwitchLevel != "" && s.KillSwitchLevel != controls.LevelNone || s.Mode == controls.ModeReadOnly {
				return context.Canceled
			}
			return nil
		},
		ModelAllowed: func(ctx context.Context, org, office string) string {
			if guard == nil {
				return ""
			}
			e := guard.Effective(ctx, org, office)
			if e.ZeroRetentionRequired && len(e.ZDRAttested) == 0 {
				return "zero_retention_unavailable"
			}
			return ""
		},
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "extraction", EntityID: id, Details: d})
		}})
	svc.Register(tr)
	dr.AddVersionHook(func(ctx context.Context, org string, f drive.File, v drive.Version) {
		go svc.OnFile(context.WithoutCancel(ctx), org, f.Path, f.ID, v.Version, v.Author.Kind)
	})
	return svc
}

// wireVoice builds dictation: the platform transcribes only when the department's data rules allow it.
func wireVoice(cfg config.Config, pg *postgres.Store, cw connWiring, guard *dataguard.Service, of *offices.Service, orch *application.Orchestrator) *api.VoiceDeps {
	d := &api.VoiceDeps{Settings: &voice.MemorySettings{}}
	if pg != nil {
		d.Settings = pg.VoiceSettings()
	}
	if orch != nil { // the runtime applies the company's provider policy: own keys, allowed providers, region, zero retention
		d.Transcriber = runtimeTranscriber{orch: orch}
		d.Speaker = runtimeSpeaker{orch: orch}
		d.Assist = func(_ context.Context, org, office string) uiassist.Model {
			return runtimeAssist{orch: orch, org: org, office: office}
		}
	}
	d.Policy = func(ctx context.Context, org, office string) (voice.Policy, bool) {
		p := voice.Policy{}
		if guard != nil {
			e := guard.Effective(ctx, org, officeOrEmpty(office))
			// zero retention, region and providers are decided by the runtime (Check/Transcribe); here only "the rules cannot be read"
			if len(e.DataRegions) == 1 && e.DataRegions[0] == "unavailable" {
				p.Unreadable = true
			}
		}
		paused := false
		if cw.ctl != nil {
			s, err := cw.ctl.State(ctx, org)
			paused = err != nil || s.KillSwitchLevel != "" && s.KillSwitchLevel != controls.LevelNone || s.Mode == controls.ModeReadOnly
		}
		return p, paused
	}
	belongs := officeStillBelongs(cfg.AuthEnabled, of)
	d.Member = func(ctx context.Context, org, user, office string) bool {
		if of == nil {
			return true
		}
		return belongs(ctx, org, user, office)
	}
	return d
}

func officeOrEmpty(o string) string {
	if o == offices.GeneralID {
		return ""
	}
	return o
}

var _ = bytes.MinRead

// runtimeTranscriber is dictation through the agent runtime (POST /v1/transcribe): the audio goes only to the runtime, which
// applies the provider policy of the department (own keys, allowed providers, region, zero retention) and the personal-data
// mode to the text that comes back; the cost goes to the ledger like any other call.
type runtimeTranscriber struct{ orch *application.Orchestrator }

func (runtimeTranscriber) Provider() string { return "runtime" }

func (t runtimeTranscriber) ctx(ctx context.Context, org, office string) context.Context {
	ctx = application.WithOrg(ctx, org)
	return application.WithRequestOffice(application.WithoutRequestOffice(ctx), officeOrEmpty(office))
}

// Check says why the department cannot use platform transcription ("" = it can).
func (t runtimeTranscriber) Check(ctx context.Context, org, office string) string {
	switch t.orch.TranscribeAvailable(t.ctx(ctx, org, office)) {
	case "":
		return ""
	case "zero_retention":
		return voice.ReasonZeroRetention
	case "region":
		return voice.ReasonRegion
	case "data_policy":
		return voice.ReasonDataPolicy
	}
	return voice.ReasonNoProvider
}

func (t runtimeTranscriber) Transcribe(ctx context.Context, org, office string, audio []byte, mime, lang string) (string, error) {
	if len(audio) == 0 {
		return "", voice.ErrUnreadable
	}
	if len(audio) > voice.MaxAudioBytes {
		return "", voice.ErrTooBig
	}
	in := application.TranscribeRequest{AudioB64: base64.StdEncoding.EncodeToString(audio), Mime: mime, Lang: lang}
	out, err := t.orch.Transcribe(t.ctx(ctx, org, office), in, len(audio)/4096)
	var blocked *application.TranscribeBlocked
	var ex *application.Exceeded
	switch {
	case errors.As(err, &blocked):
		return "", &voice.Blocked{Reason: voiceReason(blocked.Reason)}
	case errors.As(err, &ex):
		return "", voice.ErrBudget
	case err != nil:
		return "", err
	}
	return voice.CleanText(out.Text), nil
}

// voiceReason maps the application's refusal reason to the one the microphone explains.
func voiceReason(reason string) string {
	switch reason {
	case "zero_retention":
		return voice.ReasonZeroRetention
	case "region":
		return voice.ReasonRegion
	case "data_policy":
		return voice.ReasonDataPolicy
	}
	return voice.ReasonNoProvider
}

// runtimeSpeaker reads answers aloud through the runtime (POST /v1/speak): the text goes only to a provider the
// department's data policy allows, after the department's personal-data rules; the cost goes to the ledger.
type runtimeSpeaker struct{ orch *application.Orchestrator }

func (t runtimeSpeaker) ctx(ctx context.Context, org, office string) context.Context {
	ctx = application.WithOrg(ctx, org)
	return application.WithRequestOffice(application.WithoutRequestOffice(ctx), officeOrEmpty(office))
}

func (t runtimeSpeaker) Check(ctx context.Context, org, office string) string {
	switch t.orch.SpeakAvailable(t.ctx(ctx, org, office)) {
	case "":
		return ""
	case "zero_retention":
		return voice.ReasonZeroRetention
	case "region":
		return voice.ReasonRegion
	case "data_policy":
		return voice.ReasonDataPolicy
	}
	return voice.ReasonNoProvider
}

func (t runtimeSpeaker) Speak(ctx context.Context, org, office, text, lang, voiceName string) ([]byte, string, error) {
	out, err := t.orch.Speak(t.ctx(ctx, org, office), application.SpeakRequest{Text: text, Lang: lang, Voice: voiceName})
	var blocked *application.SpeakBlocked
	var ex *application.Exceeded
	switch {
	case errors.As(err, &blocked):
		return nil, "", &voice.Blocked{Reason: voiceReason(blocked.Reason)}
	case errors.As(err, &ex):
		return nil, "", voice.ErrBudget
	case err != nil:
		return nil, "", err
	}
	audio, derr := base64.StdEncoding.DecodeString(out.AudioB64)
	if derr != nil || len(audio) == 0 {
		return nil, "", voice.ErrUnreadable
	}
	mime := out.Mime
	if mime == "" {
		mime = "audio/mpeg"
	}
	return audio, mime, nil
}

// runtimeAssist is the company's model as the interface assistant's proposer (POST /v1/assist-plan). Whatever it returns is
// untrusted: internal/uiassist validates every step before the screen sees it.
type runtimeAssist struct {
	orch        *application.Orchestrator
	org, office string
}

func (a runtimeAssist) Propose(ctx context.Context, in uiassist.ModelInput) (uiassist.ModelOutput, error) {
	ctx = application.WithOrg(ctx, a.org)
	ctx = application.WithRequestOffice(application.WithoutRequestOffice(ctx), officeOrEmpty(a.office))
	req := application.AssistPlanRequest{Utterance: in.Utterance, Route: in.Route, Locale: in.Locale}
	for _, t := range in.Targets {
		req.Targets = append(req.Targets, map[string]any{"id": t.ID, "kind": t.Kind, "label": t.Label, "route": t.Route})
	}
	for _, f := range in.Forms {
		fields := make([]map[string]any, 0, len(f.Fields))
		for _, fl := range f.Fields {
			m := map[string]any{"name": fl.Name, "label": fl.Label, "type": fl.Type}
			if len(fl.Options) > 0 {
				m["options"] = fl.Options
			}
			fields = append(fields, m)
		}
		acts := make([]map[string]any, 0, len(f.Actions))
		for _, ac := range f.Actions {
			if !ac.Bulk {
				acts = append(acts, map[string]any{"id": ac.ID, "label": ac.Label, "risk": ac.Risk})
			}
		}
		form := map[string]any{"id": f.ID, "label": f.Label, "route": f.Route, "tab": f.Tab, "fields": fields, "actions": acts, "visible": f.ID == in.Visible}
		if f.ID == in.Visible {
			req.Form = form
		} else {
			req.Targets = append(req.Targets, map[string]any{"id": f.ID, "kind": "form", "label": f.Label, "route": f.Route, "tab": f.Tab})
		}
	}
	resp, err := a.orch.AssistPlan(ctx, req)
	if err != nil {
		return uiassist.ModelOutput{}, err
	}
	out := uiassist.ModelOutput{Summary: resp.Summary}
	for _, m := range resp.Steps {
		st := uiassist.Step{}
		str := func(k string) string { v, _ := m[k].(string); return v }
		st.Kind, st.Target, st.Form, st.Field, st.Value, st.Action, st.Text = str("kind"), str("target"), str("form"), str("field"), str("value"), str("action"), str("text")
		if p, ok := m["params"].(map[string]any); ok {
			st.Params = map[string]string{}
			for k, v := range p {
				if sv, ok := v.(string); ok {
					st.Params[k] = sv
				}
			}
		}
		out.Steps = append(out.Steps, st)
	}
	return out, nil
}
