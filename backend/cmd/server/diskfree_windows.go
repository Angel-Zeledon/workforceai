//go:build windows

package main

import "errors"

// diskFree is not measured on Windows (the on-premise product runs on Linux); the doctor reports it as skipped.
func diskFree(string) (free, total uint64, err error) {
	return 0, 0, errors.New("not available on Windows")
}
