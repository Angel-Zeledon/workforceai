package offices

// NamedLeaders are the people who lead a department: those the office names, else the head of the department of the
// org chart. Unlike Office.Leads it never falls back to the administrators (a department without a leader has none).
// The deployment by waves reads it for the «responsable nombrado» item of the readiness checklist.
func (m *Model) NamedLeaders(dept string) []string { return m.businessLeads(dept) }

// ParentOf is the department above dept ("" at the top).
func (m *Model) ParentOf(dept string) string { return m.parentOf(dept) }
