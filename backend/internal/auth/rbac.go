package auth

// Role is a membership role inside one organization.
type Role string

const (
	RoleOwner  Role = "owner"
	RoleAdmin  Role = "admin"
	RoleMember Role = "member"
	RoleViewer Role = "viewer"
)

// Permission is a granular capability, "<resource>:<action>".
type Permission string

const (
	PermOrgManage         Permission = "org:manage"
	PermOrgDelete         Permission = "org:delete"
	PermBillingManage     Permission = "billing:manage"
	// Finanzas (read only): the permissions of the finance function. The role system has no per-person grants yet, so
	// today they come with the owner and administrator roles; the direction-functions model maps «Finanzas» to
	// FinancePermissions so a person can hold them without being an administrator. billing:read is the plan, the
	// consumption and the invoices; contract:read the contract of the Corporativo plan (GET /contract).
	PermBillingRead  Permission = "billing:read"
	PermContractRead Permission = "contract:read"
	// PermBudgetsManage reads and sets budgets and spending caps (function Finanzas for an administrator).
	PermBudgetsManage Permission = "budgets:manage"
	PermMembersRead       Permission = "members:read"
	PermMembersInvite     Permission = "members:invite"
	PermMembersManage     Permission = "members:manage"
	PermAgentsRead        Permission = "agents:read"
	PermAgentsWrite       Permission = "agents:write"
	PermTasksRead         Permission = "tasks:read"
	PermTasksCreate       Permission = "tasks:create"
	PermTasksManage       Permission = "tasks:manage"
	PermRequestsRead      Permission = "requests:read"
	PermRequestsCreate    Permission = "requests:create"
	PermConversationsRead Permission = "conversations:read"
	PermConversationsPost Permission = "conversations:write"
	// PermConversationsDelete erases a conversation and its messages for good (admin and owner).
	PermConversationsDelete Permission = "conversations:delete"
	PermApprovalsRead       Permission = "approvals:read"
	PermApprovalsDecide     Permission = "approvals:decide"
	PermReportsRead         Permission = "reports:read"
	PermMemoriesRead        Permission = "memories:read"
	PermMemoriesWrite       Permission = "memories:write"
	PermActivityRead        Permission = "activity:read"
	PermMetricsRead         Permission = "metrics:read"
	PermAuditRead           Permission = "audit:read"
	// PermPolicyManage edits the approval rules (thresholds, double approval,
	// limits). Owner only: whoever can relax the rules must not be able to
	// approve the actions they govern as a mere admin. Agents never hold it.
	PermPolicyManage Permission = "policy:manage"
	// PermComplianceExport searches and exports the conversations, requests, approvals and audit trail of any person
	// or department for the legal department. Owner only by default: an administrator uses it only when the owner
	// delegated it to them (compliance_delegates, checked by the server on top of this permission).
	PermComplianceExport Permission = "compliance:export"

	// Connections and controls (docs/architecture/integrations-credentials.md
	// sections 10 and 14). Agents never hold any of these.
	PermConnectionsRead       Permission = "connections:read"
	PermConnectionsManage     Permission = "connections:manage"
	PermConnectionsGrant      Permission = "connections:grant"
	PermConnectionsGrantWrite Permission = "connections:grant:write"
	PermConnectionsRevoke     Permission = "connections:revoke"
	PermConnectionsUsageRead  Permission = "connections:usage:read"
	PermControlsPause         Permission = "controls:pause"
	PermControlsKillSwitch    Permission = "controls:killswitch"
	// PermControlsRelease lifts the kill switch / read-only mode: owner only.
	PermControlsRelease Permission = "controls:release"

	// Agent workspaces (docs/architecture/agent-workspaces.md sec. 7.1). Agents
	// never hold artifacts:approve or artifacts:delete: their authority over an
	// artifact is the intersection of their attachment mode and the user's rights.
	PermArtifactsRead    Permission = "artifacts:read"
	PermArtifactsCreate  Permission = "artifacts:create"
	PermArtifactsWrite   Permission = "artifacts:write"
	PermArtifactsComment Permission = "artifacts:comment"
	PermArtifactsExport  Permission = "artifacts:export"
	PermArtifactsApprove Permission = "artifacts:approve"
	PermArtifactsDelete  Permission = "artifacts:delete"
	// Drive (docs/architecture/drive.md): files and folders of the organization.
	PermFilesRead   Permission = "files:read"
	PermFilesWrite  Permission = "files:write"
	PermFilesDelete Permission = "files:delete"
	PermFilesGrant  Permission = "files:grant" // give an agent read access to more folders
	// Skill library (docs/architecture/skills.md): anyone reads; members create
	// drafts, edit and import; only administrators review, activate, disable and delete.
	PermSkillsRead   Permission = "skills:read"
	PermSkillsWrite  Permission = "skills:write"
	PermSkillsReview Permission = "skills:review"
	// Coins and shop (docs/architecture/rewards.md): everybody sees the wallet,
	// the ledger and the catalog; members spend the coins the work earned.
	PermShopRead Permission = "shop:read"
	PermShopBuy  Permission = "shop:buy"
)

// FinancePermissions is what the «Finanzas» function reads: billing, the contract and the budgets (metrics:read already
// shows the spend of each department). Read only: nothing here changes a plan, a contract or a budget.
var FinancePermissions = []Permission{PermBillingRead, PermContractRead, PermMetricsRead}

func set(ps ...Permission) map[Permission]struct{} {
	m := make(map[Permission]struct{}, len(ps))
	for _, p := range ps {
		m[p] = struct{}{}
	}
	return m
}

func union(base map[Permission]struct{}, ps ...Permission) map[Permission]struct{} {
	m := make(map[Permission]struct{}, len(base)+len(ps))
	for k := range base {
		m[k] = struct{}{}
	}
	for _, p := range ps {
		m[p] = struct{}{}
	}
	return m
}

// Each role is a strict superset of the one below it.
var (
	viewerPerms = set(
		PermMembersRead, PermAgentsRead, PermTasksRead, PermRequestsRead,
		PermConversationsRead, PermApprovalsRead, PermReportsRead,
		PermMemoriesRead, PermActivityRead, PermMetricsRead,
		PermArtifactsRead, PermFilesRead, PermSkillsRead, PermShopRead,
	)
	memberPerms = union(viewerPerms,
		PermRequestsCreate, PermTasksCreate, PermConversationsPost, PermMemoriesWrite,
		PermConnectionsRead,
		PermArtifactsCreate, PermArtifactsWrite, PermArtifactsComment, PermArtifactsExport,
		PermFilesWrite, PermSkillsWrite, PermShopBuy,
	)
	adminPerms = union(memberPerms,
		PermOrgManage, PermMembersInvite, PermMembersManage, PermAgentsWrite,
		PermTasksManage, PermApprovalsDecide, PermAuditRead, PermBillingRead, PermContractRead,
		PermConnectionsManage, PermConnectionsGrant, PermConnectionsGrantWrite, PermConnectionsRevoke,
		PermConnectionsUsageRead, PermControlsPause, PermControlsKillSwitch,
		PermArtifactsApprove, PermArtifactsDelete,
		PermFilesDelete, PermFilesGrant, PermSkillsReview, PermConversationsDelete,
		// held by an administrator only through the function that opens them (functions.go)
		PermBillingManage, PermBudgetsManage, PermComplianceExport,
	)
	ownerPerms = union(adminPerms, PermOrgDelete, PermBillingManage, PermControlsRelease, PermPolicyManage, PermComplianceExport)

	rolePerms = map[Role]map[Permission]struct{}{
		RoleViewer: viewerPerms,
		RoleMember: memberPerms,
		RoleAdmin:  adminPerms,
		RoleOwner:  ownerPerms,
	}
)

// Valid reports whether r is a known role.
func (r Role) Valid() bool { _, ok := rolePerms[r]; return ok }

// Rank orders roles; unknown roles rank 0 (no privileges).
func (r Role) Rank() int {
	switch r {
	case RoleOwner:
		return 4
	case RoleAdmin:
		return 3
	case RoleMember:
		return 2
	case RoleViewer:
		return 1
	}
	return 0
}

// Permissions returns a copy of the role's permissions.
func (r Role) Permissions() []Permission {
	out := make([]Permission, 0, len(rolePerms[r]))
	for p := range rolePerms[r] {
		out = append(out, p)
	}
	return out
}

// Has reports whether the role grants perm. Unknown roles grant nothing.
func (r Role) Has(perm Permission) bool {
	_, ok := rolePerms[r][perm]
	return ok
}

// CanAssign reports whether an actor with role `actor` may grant `target`.
// Owners can grant anything; admins only member/viewer; others nothing. No one
// can grant a role above their own, which prevents privilege escalation.
func CanAssign(actor, target Role) bool {
	if !target.Valid() {
		return false
	}
	switch actor {
	case RoleOwner:
		return true
	case RoleAdmin:
		return target.Rank() < RoleAdmin.Rank()
	}
	return false
}

// CanManage reports whether `actor` may change or remove a member currently
// holding `current`. Owners manage everyone; admins manage only members below
// admin; nobody else manages anyone.
func CanManage(actor, current Role) bool {
	switch actor {
	case RoleOwner:
		return current.Valid()
	case RoleAdmin:
		return current.Valid() && current.Rank() < RoleAdmin.Rank()
	}
	return false
}
