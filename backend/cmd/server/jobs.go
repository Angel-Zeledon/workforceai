package main

import (
	"context"
	"log/slog"
	"os"
	"strconv"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/infrastructure/postgres"
)

// wireJobQueue installs the shared job queue (internal/application/jobs.go) on the orchestrator. Without Postgres there is
// nothing to share and the deployment works exactly as before (the returned channel is already closed).
//
// WORKFORCE_INSTANCE_ID names this instance (stable across restarts: the hostname by default); WORKFORCE_JOB_LEASE_SECONDS
// is the lease (30 by default): an instance that dies is replaced after that long.
func wireJobQueue(ctx context.Context, log *slog.Logger, pg *postgres.Store, orch *application.Orchestrator) <-chan struct{} {
	if pg == nil {
		done := make(chan struct{})
		close(done)
		return done
	}
	inst := os.Getenv("WORKFORCE_INSTANCE_ID")
	if inst == "" {
		inst, _ = os.Hostname()
	}
	if inst == "" {
		inst = "instance-" + strconv.Itoa(os.Getpid())
	}
	lease := application.DefaultJobLease
	if n, err := strconv.Atoi(os.Getenv("WORKFORCE_JOB_LEASE_SECONDS")); err == nil && n >= 5 {
		lease = time.Duration(n) * time.Second
	}
	orch.SetJobQueue(&postgres.JobQueue{S: pg}, inst, lease)
	log.Info("shared job queue", "instance", inst, "lease", lease.String())
	return orch.StartJobWorker(ctx, 0)
}
