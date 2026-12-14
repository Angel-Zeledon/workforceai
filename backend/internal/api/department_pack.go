package api

import (
	"context"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/approvalprofiles"
	"aiworkforce/backend/internal/deptdefaults"
	"aiworkforce/backend/internal/deptpacks"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/requestlib"
	"aiworkforce/backend/internal/roles"
)

// applyDepartmentPack gives a department that was just built the rest of its pack (internal/deptpacks): the example
// requests published in the request library at department level, and the suggested recurring tasks as a note in the
// department's folder. The agents, their default skills and the folder tree are already in place (the profession's
// roles and folders). It grants nothing, is best-effort (a failure is only logged) and does it once: a title that the
// department's library already has is not added again.
func (s *server) applyDepartmentPack(ctx context.Context, org string, v offices.Viewer, o offices.Office, prof roles.Profession, created []string) {
	// the department's type decides its first week, its sample files and its success criteria
	if s.DeptStart != nil {
		if err := s.DeptStart.SetProfession(ctx, org, o.ID, prof.Key, v.UserID, time.Now().UTC()); err != nil {
			s.Log.Warn("teams: department type not recorded", "office", o.ID, "err", err)
		}
	}
	loc := s.teamLocale(ctx, org)
	s.applyApprovalProfile(ctx, org, v, o, prof.Key, loc)
	pack, ok := deptpacks.For(prof.Key)
	if !ok {
		return
	}
	added := 0
	if s.RequestLibrary != nil {
		added = s.publishPackRequests(ctx, org, v, o, pack, loc, created)
	}
	note := false
	if s.Drive != nil {
		if f, err := s.Drive.OfficeFolder(ctx, o.ID); err != nil {
			s.Log.Warn("teams: department pack without folder", "office", o.ID, "err", err)
		} else {
			name, body := pack.TasksNote(loc)
			if _, err := s.Drive.Write(ctx, drive.System(), drive.WriteInput{Path: f.Path + "/" + name, Data: []byte(body),
				Message: "department pack", Source: "department_pack"}); err != nil {
				s.Log.Warn("teams: suggested tasks not written", "office", o.ID, "err", err)
			} else {
				note = true
			}
		}
	}
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: v.UserID, Action: "department.pack_applied", Entity: "office", EntityID: o.ID,
			Details: map[string]any{"profession": prof.Key, "requests": added, "tasks_note": note}})
	}
}

// publishPackRequests adds the pack's example requests to the department's library as published ones and returns how
// many it added. The agent a request names is the one hired for that specialty in this department, when there is one.
func (s *server) publishPackRequests(ctx context.Context, org string, v offices.Viewer, o offices.Office, pack deptpacks.Pack, loc string, created []string) int {
	agentOf := map[string]string{}
	if agents, err := s.Store.ListAgents(ctx, org); err == nil {
		for _, id := range created {
			for _, a := range agents {
				if a.ID == id {
					agentOf[a.Role] = a.ID
				}
			}
		}
	}
	have := map[string]bool{}
	if items, err := s.RequestLibrary.List(ctx, org); err == nil {
		for _, it := range items {
			if it.OfficeID == o.ID {
				have[it.Title] = true
			}
		}
	}
	author := v.UserID
	if author == "" {
		author = "system"
	}
	now, added := time.Now().UTC(), 0
	for i, r := range pack.Requests(loc) {
		if have[r.Title] {
			continue
		}
		in, err := requestlib.Clean(requestlib.Input{Title: r.Title, Text: r.Text, AgentID: agentOf[r.AgentRole], Schema: r.Fields})
		if err != nil {
			s.Log.Warn("teams: pack request skipped", "profession", pack.Profession, "err", err)
			continue
		}
		it := requestlib.NewItem(author, in, now.Add(time.Duration(i)*time.Millisecond)) // keeps the pack's order in the list
		it.OfficeID, it.Status = o.ID, requestlib.Published
		if err := s.RequestLibrary.Put(ctx, org, it); err != nil {
			s.Log.Warn("teams: pack request not saved", "profession", pack.Profession, "err", err)
			continue
		}
		added++
	}
	return added
}

// applyApprovalProfile gives a department that was just built the approval chain of its kind (internal/approvalprofiles):
// its starting rules (the level its agents start with and "nothing leaves without approval", only when the department has
// none of its own and only when the person who builds it is the direction) and a note with the chain in its folder, which
// the leader edits. It only asks for more supervision, grants nothing and is best-effort (a failure is only logged).
func (s *server) applyApprovalProfile(ctx context.Context, org string, v offices.Viewer, o offices.Office, profession, loc string) {
	prof, ok := approvalprofiles.For(profession)
	if !ok {
		return
	}
	rules, note, tiers := false, false, 0
	// the amount tiers of the chain, live on top of the company's matrix (only the direction sets them, once)
	if s.SoD != nil && v.Admin {
		sctx := application.WithOrg(ctx, org)
		if rows := prof.Rows(s.SoD.OrgAuthorityCurrency(sctx)); len(rows) > 0 && len(s.SoD.DepartmentTiers(sctx, o.ID)) == 0 {
			if got, err := s.SoD.SetDepartmentTiers(sctx, v.UserID, o.ID, o.Name, nil, rows, false); err != nil {
				s.Log.Warn("teams: approval profile tiers not applied", "office", o.ID, "err", err)
			} else {
				tiers = len(got)
			}
		}
	}
	if s.DeptDefaults != nil && v.Admin {
		a := deptdefaults.Actor{ID: v.UserID, Admin: true}
		if cur, err := s.DeptDefaults.Get(ctx, a, o.ID); err == nil && cur.Defaults.IsZero() {
			level, nothing := prof.Defaults.DefaultLevel, prof.Defaults.NothingLeaves
			if _, _, err := s.DeptDefaults.Put(ctx, a, o.ID, deptdefaults.Input{DefaultLevel: &level, NothingLeaves: &nothing}, false); err != nil {
				s.Log.Warn("teams: approval profile rules not applied", "office", o.ID, "err", err)
			} else {
				rules = true
			}
		}
	}
	if s.Drive != nil {
		if f, err := s.Drive.OfficeFolder(ctx, o.ID); err == nil {
			name, body := prof.Note(loc)
			if _, err := s.Drive.Write(ctx, drive.System(), drive.WriteInput{Path: f.Path + "/" + name, Data: []byte(body),
				Message: "approval profile", Source: "department_pack"}); err != nil {
				s.Log.Warn("teams: approval chain note not written", "office", o.ID, "err", err)
			} else {
				note = true
			}
		}
	}
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: v.UserID, Action: "department.approval_profile_applied", Entity: "office", EntityID: o.ID,
			Details: map[string]any{"profession": profession, "rules": rules, "note": note, "tiers": tiers, "version": prof.Version}})
	}
}
