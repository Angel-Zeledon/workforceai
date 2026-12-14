package application

import "strings"

// IsInternalSkillFile reports whether a path is the SKILL.md of a skill package: the agent reads it to know how to
// work, so it is never a source the person can cite.
func IsInternalSkillFile(p string) bool {
	p = strings.ToLower(strings.ReplaceAll(strings.TrimSpace(p), "\\", "/"))
	return p == "skill.md" || strings.HasSuffix(p, "/skill.md")
}
