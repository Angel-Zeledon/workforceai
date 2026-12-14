// Package i18nguard fails the build when a text the person sees is written for es and en but not for pt.
package i18nguard

import (
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"testing"
)

// A language decision in code: `== "en"`, `case "en"`, a map key "en": or HasPrefix(x, "en"). A file that makes one
// must also mention "pt" (a branch, a map key, a normalizer): otherwise Portuguese silently falls back to Spanish.
var enDecision = regexp.MustCompile(`==\s*"en"|case\s+"en"|"en"\s*:|HasPrefix\([^)]*"en[-"]|\bEN\s+string`)

// notUserText lists files whose "en" is not the language of a text a person reads (word lists used to detect the
// language of a request, stop words, language codes of a sample set...). Each one says why.
var notUserText = map[string]string{
	"projects/planchange.go":          "Spanish stop word «en» (in), not a language",
	"contentops/claims.go":            "Spanish stop word «en» (in), not a language",
	"redteam/types.go":                "attack-language list of the red-team library, not a UI text",
	"redteam/library.go":              "attack-language list of the red-team library, not a UI text",
	"redteam/service.go":              "attack-language list of the red-team library, not a UI text",
	"redteam/export.go":               "attack-language list of the red-team library, not a UI text",
	"application/request_language.go": "language detection of a request (has pt)",
}

// knownGaps are texts that still have no pt. They are listed so the gap is visible and shrinks: remove the entry when the
// file gets its Portuguese. A new file cannot be added here without saying why.
var knownGaps = map[string]string{
	"rewards/catalog.go":                       "shop catalog (catalog.json): about 975 item names and descriptions in es/en only; pt falls back to es",
	"artifacts/metrics.go":                     "reads a name from a template {es,en} map; pt comes from texts_pt.go, templates still es/en",
	"catalog/catalog.go":                       "workflow/pack/tax template catalog JSON has no pt; pt falls back to es",
	"projects/engine.go":                       "pt text lives in projects/i18n_pt.go; this branch only picks the task description",
	"projects/inputs.go":                       "pt text lives in projects/i18n_pt.go",
	"projects/quality.go":                      "pt text lives in projects/i18n_pt.go",
	"projects/templates_cashclose.go":          "large template catalog still es/en; pt falls back to es",
	"projects/templates_giant_builder.go":      "large template catalog still es/en; pt falls back to es",
	"projects/templates_multinational.go":      "large template catalog still es/en; pt falls back to es",
	"projects/templates_multinational_i18n.go": "large template catalog still es/en; pt falls back to es",
	"demodata/groupclose.go":                   "sample group-close data: account and country names and the materiality policy in es/en only",
}

func TestEveryLanguageDecisionHasPortuguese(t *testing.T) {
	root := ".."
	var bad []string
	err := filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() || !strings.HasSuffix(p, ".go") || strings.HasSuffix(p, "_test.go") {
			return err
		}
		rel, _ := filepath.Rel(root, p)
		rel = filepath.ToSlash(rel)
		if strings.HasPrefix(rel, "i18nguard/") {
			return nil
		}
		b, err := os.ReadFile(p)
		if err != nil {
			return err
		}
		src := string(b)
		if !enDecision.MatchString(src) || strings.Contains(src, `"pt"`) || strings.Contains(src, `"pt-`) {
			return nil
		}
		if _, ok := notUserText[rel]; ok {
			return nil
		}
		if _, ok := knownGaps[rel]; ok {
			return nil
		}
		bad = append(bad, rel)
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	sort.Strings(bad)
	if len(bad) > 0 {
		t.Fatalf("these files choose between es and en but have no pt (add pt, or list the file in notUserText with the reason):\n  %s", strings.Join(bad, "\n  "))
	}
}
