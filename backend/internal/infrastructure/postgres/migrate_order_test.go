package postgres

import (
	"slices"
	"sort"
	"testing"
)

func TestSortMigrationsIsNumeric(t *testing.T) {
	got := []string{"1010_tree.sql", "999_x.sql", "100_a.sql", "001_init.sql", "101_b.sql", "1000_y.sql"}
	sortMigrations(got)
	want := []string{"001_init.sql", "100_a.sql", "101_b.sql", "999_x.sql", "1000_y.sql", "1010_tree.sql"}
	if !slices.Equal(got, want) {
		t.Fatalf("order = %v", got)
	}
}

// The files that exist today keep exactly the order they had with the old text sort (already applied in production).
func TestSortMigrationsKeepsTheOrderOfTodaysFiles(t *testing.T) {
	entries, err := migrationsFS.ReadDir("migrations")
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, e := range entries {
		if len(e.Name()) > 4 && e.Name()[3] == '_' { // the three-digit files
			names = append(names, e.Name())
		}
	}
	text := slices.Clone(names)
	sort.Strings(text)
	sortMigrations(names)
	if !slices.Equal(text, names) {
		t.Fatal("numeric order differs from the text order for three-digit files")
	}
}
