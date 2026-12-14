package application

import (
	"testing"
	"time"
)

// The instructions of a skill (SKILL.md) are never a source of the person, however many times they were read.
func TestBuildSourcesHidesSkillFiles(t *testing.T) {
	rs := &run{}
	at := time.Now()
	rs.recordSources("t1", []ReadSource{
		{Kind: SourceFile, FileID: "s1", Path: "/Shared/Skills/conciliar/v1/SKILL.md", Version: 1, Hash: "a"},
		{Kind: SourceFile, FileID: "s2", Path: "skills/otra/SKILL.md", Version: 1, Hash: "b"},
		{Kind: SourceFile, FileID: "f1", Path: "/finanzas/a.csv", Version: 1, Hash: "c"},
	}, at)
	got := buildSources(rs.seenOf("t1"), RunTaskRequest{}, nil)
	if len(got) != 1 || got[0].Path != "/finanzas/a.csv" {
		t.Fatalf("sources: %+v", got)
	}
	if !IsInternalSkillFile(`C:\x\skill.MD`) || IsInternalSkillFile("/a/skill.md.txt") {
		t.Fatal("IsInternalSkillFile")
	}
}
