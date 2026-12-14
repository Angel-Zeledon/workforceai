package application

import (
	"fmt"
	"strings"
)

// localSummaryPT is LocalSummary in Brazilian Portuguese (same shape as the Spanish and English ones).
func localSummaryPT(in SummarizeRequest) string {
	var b strings.Builder
	switch in.Mode {
	case "meeting":
		fmt.Fprintf(&b, "Conclusão da reunião: %s\n", in.Topic)
	case "daily":
		b.WriteString("Resumo do dia\n")
	default:
		fmt.Fprintf(&b, "Resumo da conversa (%d mensagens)\n", len(in.Messages))
	}
	if in.PreviousSummary != "" {
		b.WriteString("Antes: " + truncate(in.PreviousSummary, 400) + "\n")
	}
	msgs := in.Messages
	if len(msgs) > 12 {
		msgs = msgs[len(msgs)-12:]
	}
	for _, m := range msgs {
		fmt.Fprintf(&b, "- %s: %s\n", m.From, truncate(strings.Join(strings.Fields(m.Text), " "), 140))
	}
	return strings.TrimSpace(b.String())
}
