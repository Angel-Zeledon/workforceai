package gateway

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
)

func TestOutboundLabelIsAppendedToSendAndDraftOnce(t *testing.T) {
	g := &Gateway{OutboundLabel: func(_ context.Context, org, lang string) string {
		if org != "o1" {
			t.Errorf("org = %q", org)
		}
		return "Generado con ayuda de IA."
	}}
	for _, action := range []string{"send", "draft"} {
		args := map[string]any{"to": []string{"a@b.com"}, "body": "Hola,\nsaludos.\n"}
		got := g.withOutboundLabel(context.Background(), application.GatewayCall{Org: "o1", Action: action}, args)
		b := got["body"].(string)
		if !strings.HasSuffix(b, "\n\n-- \nGenerado con ayuda de IA.") || !strings.HasPrefix(b, "Hola,\nsaludos.") {
			t.Fatalf("%s body = %q", action, b)
		}
		if args["body"] != "Hola,\nsaludos.\n" {
			t.Fatalf("%s: the original arguments were changed", action)
		}
		again := g.withOutboundLabel(context.Background(), application.GatewayCall{Org: "o1", Action: action}, got)
		if again["body"] != b {
			t.Fatalf("%s: the legend was added twice", action)
		}
	}
}

func TestOutboundLabelNotAddedToReadsOrWhenOff(t *testing.T) {
	on := &Gateway{OutboundLabel: func(context.Context, string, string) string { return "IA" }}
	args := map[string]any{"body": "texto"}
	if got := on.withOutboundLabel(context.Background(), application.GatewayCall{Action: "read"}, args); got["body"] != "texto" {
		t.Errorf("a read got a legend: %v", got)
	}
	off := &Gateway{OutboundLabel: func(context.Context, string, string) string { return "" }}
	if got := off.withOutboundLabel(context.Background(), application.GatewayCall{Action: "send"}, args); got["body"] != "texto" {
		t.Errorf("with the legend off the body changed: %v", got)
	}
	none := &Gateway{}
	if got := none.withOutboundLabel(context.Background(), application.GatewayCall{Action: "send"}, args); got["body"] != "texto" {
		t.Errorf("without a hook the body changed: %v", got)
	}
}
