package offices

// ExplicitLeads are the people named as leaders of the office itself. Unlike Office.Leads it never falls back to the
// administrators of an office without a leader (the directory sync and the access reviews must tell the two apart).
func (m *Model) ExplicitLeads(office string) []string { return keys(m.lead[office]) }

// MemberOfficesOf are the offices (General left out) that have the person as an explicit member row.
func (m *Model) MemberOfficesOf(user string) []string {
	var out []string
	for _, o := range m.offices {
		if !o.General && m.member[o.ID][user] {
			out = append(out, o.ID)
		}
	}
	return out
}
