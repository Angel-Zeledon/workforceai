package m365

import (
	"context"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Publisher is the event port (same shape as application.Publisher).
type Publisher interface {
	Publish(ctx context.Context, e domain.Event) error
}

// Observer decorates the event publisher like slackapp.Observer: events pass through unchanged and first; an approval request is
// then offered, in the background, to the people who decide it and have talked to the bot.
type Observer struct {
	Inner Publisher
	mu    sync.RWMutex
	svc   *Service
}

// Bind installs the service (built after the publisher).
func (o *Observer) Bind(s *Service) {
	o.mu.Lock()
	o.svc = s
	o.mu.Unlock()
}

// Publish implements Publisher.
func (o *Observer) Publish(ctx context.Context, e domain.Event) error {
	err := o.Inner.Publish(ctx, e)
	if e.Type != domain.EvApprovalRequest {
		return err
	}
	o.mu.RLock()
	svc := o.svc
	o.mu.RUnlock()
	if svc == nil {
		return err
	}
	ap, ok := approvalOf(e.Payload)
	if !ok {
		return err
	}
	org := e.OrgID
	svc.spawn(func() {
		c, cancel := context.WithTimeout(context.WithoutCancel(ctx), 60*time.Second)
		defer cancel()
		svc.NotifyApproval(c, org, ap)
	})
	return err
}

func approvalOf(payload any) (domain.Approval, bool) {
	if p, ok := payload.(map[string]any); ok {
		switch a := p["approval"].(type) {
		case domain.Approval:
			return a, a.ID != ""
		case *domain.Approval:
			if a != nil {
				return *a, a.ID != ""
			}
		}
	}
	return domain.Approval{}, false
}
