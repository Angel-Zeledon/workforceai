package application

import (
	"context"
	"fmt"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
	"aiworkforce/backend/internal/policy"
)

// Independence of the expense audit (audit 2026-12-09, «Auditoría de gastos»): the audit is not done, nor its
// findings consolidated, by the agent or the department that recorded the expenses. The template marks its steps
// with the duty «expense_audit» (the catalog sets it, never the runtime), and the system:
//
//   - remembers which agents (and departments) recorded expenses, from the tool calls it saw them make;
//   - before an audit step runs, refuses the agent that recorded them, any agent of a department that did, and any
//     agent of the accounting role or of an accounting department (they are the presumed recorders: accounting
//     keeps the books), whatever the agent is called now: the identity is the agent's id and its department, and
//     renaming the agent or changing its title changes neither;
//   - looks for another agent that is independent (the internal auditor first) and gives it the step; with none, the
//     step stops and says what to do;
//   - asks the person who approves the findings to be someone who did not record the expenses (the matrix).

// ExpenseRecorder is who recorded expenses, and for which period.
type ExpenseRecorder struct {
	AgentID    string    `json:"agent_id"`
	Department string    `json:"department,omitempty"`
	Role       string    `json:"role,omitempty"`
	Period     string    `json:"period,omitempty"`
	At         time.Time `json:"at"`
}

type expenseRecorders struct {
	List []ExpenseRecorder `json:"list"`
}

const maxExpenseRecorders = 5000

// NoteExpenseTool remembers that the agent recorded expenses when a tool request does (create, register, edit an
// expense). Reads and other actions leave nothing.
func (s *SoD) NoteExpenseTool(ctx context.Context, agent domain.Agent, tr ToolRequest) {
	if s == nil {
		return
	}
	c := policy.Classify(tr.Tool, tr.Action, tr.Args)
	if c.Duty != policy.DutyExpenseRecord {
		return
	}
	period := policy.PeriodOf(tr.Args)
	dept := ""
	if agent.Department != nil {
		dept = *agent.Department
	}
	var st expenseRecorders
	_ = s.finUpdate(ctx, scopeExpenseRec, &st, func() error {
		for _, r := range st.List {
			if r.AgentID == agent.ID && r.Period == period && r.Department == dept {
				return nil
			}
		}
		st.List = append(st.List, ExpenseRecorder{AgentID: agent.ID, Department: dept, Role: agent.Role, Period: period, At: s.now()})
		if len(st.List) > maxExpenseRecorders {
			st.List = st.List[len(st.List)-maxExpenseRecorders:]
		}
		return nil
	})
}

type auditStepRec struct {
	Task   string    `json:"task"`
	Period string    `json:"period,omitempty"`
	At     time.Time `json:"at"`
}

type auditSteps struct {
	List []auditStepRec `json:"list"`
}

// noteAuditStep remembers that a task is a step of the audit of expenses (whoever asked for it, person or not).
func (s *SoD) noteAuditStep(ctx context.Context, taskID string, pt PlannedTask) {
	if s == nil || policy.Duty(pt.Duty) != policy.DutyExpenseAudit {
		return
	}
	period := ""
	for _, sub := range plannedSubjects(pt.Subject) {
		if p, ok := strings.CutPrefix(sub, "period:"); ok {
			period = p
		}
	}
	var st auditSteps
	_ = s.finUpdate(ctx, scopeAuditSteps, &st, func() error {
		st.List = append(st.List, auditStepRec{Task: taskID, Period: period, At: s.now()})
		if len(st.List) > maxExpenseRecorders {
			st.List = st.List[len(st.List)-maxExpenseRecorders:]
		}
		return nil
	})
}

// auditStep says whether the task is a step of the audit of expenses, and of which period ("" when unknown).
func (s *SoD) auditStep(ctx context.Context, taskID string) (period string, ok bool) {
	var st auditSteps
	s.finRead(ctx, scopeAuditSteps, &st)
	for _, r := range st.List {
		if r.Task == taskID {
			return r.Period, true
		}
	}
	return "", false
}

// IsExpenseAuditStep says whether a task is a step of the audit of expenses.
func (s *SoD) IsExpenseAuditStep(ctx context.Context, taskID string) bool {
	if s == nil {
		return false
	}
	_, ok := s.auditStep(ctx, taskID)
	return ok
}

func deptOf(a domain.Agent) string {
	if a.Department == nil {
		return ""
	}
	return finrules.Fold(*a.Department)
}

func isAccountingDept(d string) bool {
	for _, w := range []string{"contab", "account", "tesor", "treasur", "contabil", "finanz", "financ", "cuentas por pagar", "payable"} {
		if strings.Contains(d, w) {
			return true
		}
	}
	return false
}

// Independent says whether the agent may do the audit step of the task, and if not, why (plain words). others are the
// agents of the organization, to know which departments keep the books.
func (s *SoD) Independent(ctx context.Context, taskID string, agent domain.Agent) (bool, string) {
	if s == nil {
		return true, ""
	}
	period, isStep := s.auditStep(ctx, taskID)
	if !isStep {
		return true, ""
	}
	var st expenseRecorders
	s.finRead(ctx, scopeExpenseRec, &st)
	myDept := deptOf(agent)
	for _, r := range st.List {
		if r.Period != "" && period != "" && r.Period != period {
			continue
		}
		switch {
		case r.AgentID == agent.ID:
			return false, fmt.Sprintf("%s registró los gastos que se auditan: quien los registra no los audita.", agent.Name)
		case myDept != "" && myDept == finrules.Fold(r.Department):
			return false, fmt.Sprintf("%s trabaja en el departamento que registró los gastos (%s): la auditoría debe hacerla otra área.", agent.Name, r.Department)
		}
	}
	switch {
	case agent.Role == "accounting" || agent.Role == "finance_treasury":
		return false, fmt.Sprintf("%s es de contabilidad, que es quien registra los gastos: la auditoría debe hacerla auditoría interna u otra área.", agent.Name)
	case isAccountingDept(myDept):
		return false, fmt.Sprintf("%s trabaja en un departamento de contabilidad o finanzas, que registra los gastos: la auditoría debe hacerla otra área.", agent.Name)
	}
	return true, ""
}

// PickIndependent chooses, among the agents, the one that may do the step: the internal auditor first, then any
// other independent agent that is not an assistant of the entry. "" when there is none.
func (s *SoD) PickIndependent(ctx context.Context, taskID string, agents map[string]domain.Agent) string {
	best, bestRank := "", 99
	for id, a := range agents {
		if ok, _ := s.Independent(ctx, taskID, a); !ok {
			continue
		}
		rank := 99
		switch a.Role {
		case AuditorRole:
			rank = 0
		case "analyst", "data_analyst":
			rank = 1
		default:
			continue // only an auditor or an analyst takes an audit
		}
		if rank < bestRank || (rank == bestRank && id < best) {
			best, bestRank = id, rank
		}
	}
	return best
}

// PickAuditor is the internal auditor of the company, when it has one that is independent of the expenses ("" when
// it has none: the audit then goes to PickIndependent). A company hires the role from the catalog; it is not seeded.
func (s *SoD) PickAuditor(ctx context.Context, taskID string, agents map[string]domain.Agent) string {
	best := ""
	for id, a := range agents {
		if a.Role != AuditorRole {
			continue
		}
		if ok, _ := s.Independent(ctx, taskID, a); ok && (best == "" || id < best) {
			best = id
		}
	}
	return best
}
