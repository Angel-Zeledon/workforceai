package postgres

// MigrationNames lists the migrations this build carries, in the order they are applied (read-only: nothing is applied).
// `server ctl doctor` compares them with schema_migrations to say whether the database is behind or ahead of the binary.
func MigrationNames() []string {
	entries, err := migrationsFS.ReadDir("migrations")
	if err != nil {
		return nil
	}
	names := make([]string, 0, len(entries))
	for _, e := range entries {
		names = append(names, e.Name())
	}
	sortMigrations(names)
	return names
}
