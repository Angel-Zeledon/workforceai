package evidence

import (
	"bufio"
	"bytes"
	"strings"
	"time"
)

// ParseGitLog reads the output of
//
//	git log --date=iso-strict --pretty=format:'%H%x1f%aI%x1f%an%x1f%s%x1f%D'
//
// and keeps the commits whose author date is inside the period. %D carries the tags ("HEAD -> main, tag: v1.2").
func ParseGitLog(data []byte, p Period) []Change {
	out := []Change{}
	sc := bufio.NewScanner(bytes.NewReader(data))
	sc.Buffer(make([]byte, 0, 64*1024), 1<<20)
	for sc.Scan() {
		f := strings.Split(sc.Text(), "\x1f")
		if len(f) < 4 {
			continue
		}
		t, err := time.Parse(time.RFC3339, f[1])
		if err != nil || t.Before(p.From) || !t.Before(p.To) {
			continue
		}
		c := Change{Commit: f[0], Date: t.UTC().Format(time.RFC3339), Author: f[2], Subject: f[3]}
		if len(f) > 4 {
			for _, ref := range strings.Split(f[4], ",") {
				if ref = strings.TrimSpace(ref); strings.HasPrefix(ref, "tag: ") {
					c.Tag = strings.TrimPrefix(ref, "tag: ")
				}
			}
		}
		out = append(out, c)
	}
	return out
}
