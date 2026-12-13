package application

import "time"

import "aiworkforce/backend/internal/domain"

// ApprovalNextReminder exposes the reminder schedule to the tests of package application_test.
func ApprovalNextReminder(a *Approvals, ap domain.Approval, every int, now time.Time) (time.Time, int) {
	return a.nextReminder(ap, every, now)
}
