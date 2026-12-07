package main

import (
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/requestlib"
)

// wireRequestLibrary builds the "Biblioteca de pedidos" store: Postgres (migration 860) or in memory.
func wireRequestLibrary(pg *postgres.Store) requestlib.Store {
	if pg != nil {
		return &postgres.RequestLibraryStore{S: pg}
	}
	return requestlib.NewMemStore()
}
