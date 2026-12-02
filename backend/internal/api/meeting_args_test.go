package api_test

import "testing"

// QA case 22: "/reunion ventas contabilidad: ..." failed with unknown_agent "ventas contabilidad" when the agents
// arrived as one string; every shape of the list must resolve the area words.
func TestMeetingAgentsInAnyShape(t *testing.T) {
	e := newCmdEnv(t, cmdOpts{})
	for _, body := range []map[string]any{
		{"command": "meeting", "raw": "/reunion ventas contabilidad: subir los precios un 5 % en enero"},
		{"command": "meeting", "args": map[string]any{"agents": []any{"ventas", "contabilidad"}, "topic": "subir los precios"}},
		{"command": "meeting", "args": map[string]any{"agents": "ventas contabilidad", "topic": "subir los precios"}},
		{"command": "meeting", "args": map[string]any{"agents": "ventas, contabilidad", "topic": "subir los precios"}},
	} {
		if st, out := e.run(e.member, body); st != 200 {
			t.Errorf("%v -> %d %v", body, st, out)
		}
	}
	if st, _ := e.run(e.member, map[string]any{"command": "meeting", "args": map[string]any{"agents": "ventas marciano", "topic": "x"}}); st != 400 {
		t.Errorf("an unknown agent in the list must still be refused, got %d", st)
	}
}
