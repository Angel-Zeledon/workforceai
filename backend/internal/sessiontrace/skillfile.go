package sessiontrace

import "strings"

func isSkillFile(p string) bool {
	p = strings.ToLower(strings.ReplaceAll(strings.TrimSpace(p), "\\", "/"))
	return p == "skill.md" || strings.HasSuffix(p, "/skill.md")
}
