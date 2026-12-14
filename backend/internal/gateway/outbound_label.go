package gateway

import (
	"context"
	"strings"

	"aiworkforce/backend/internal/application"
)

// The legend «generated with the help of AI» on what an agent sends out (EU AI Act art. 50: whoever receives a text an
// AI wrote is told so). It is a company setting (contentops.LabelPolicy: on by default, off with mode «never» or
// OutboundOff), added after the DLP look and before the connector runs, so it also goes on an approved or a held send.

// labelledAction: the actions that write a message the recipient reads.
func labelledAction(a string) bool { return a == "send" || a == "draft" }

// withOutboundLabel returns the arguments with the legend appended to the body of a send or draft; the original map is
// not touched. Nothing changes without a hook, without a legend or when the body already carries it.
func (g *Gateway) withOutboundLabel(ctx context.Context, c application.GatewayCall, args map[string]any) map[string]any {
	if g.OutboundLabel == nil || !labelledAction(c.Action) {
		return args
	}
	body, ok := args["body"].(string)
	if !ok || strings.TrimSpace(body) == "" {
		return args
	}
	lang, _ := args["locale"].(string)
	label := g.OutboundLabel(ctx, c.Org, lang)
	out, changed := AppendLabel(body, label)
	if !changed {
		return args
	}
	cp := make(map[string]any, len(args))
	for k, v := range args {
		cp[k] = v
	}
	cp["body"] = out
	return cp
}

// AppendLabel puts the legend after the text, once.
func AppendLabel(body, label string) (string, bool) {
	if label == "" || strings.Contains(body, label) {
		return body, false
	}
	return strings.TrimRight(body, "\n ") + "\n\n-- \n" + label, true
}
