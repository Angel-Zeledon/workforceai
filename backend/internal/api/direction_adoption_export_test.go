package api

import "time"

// SetAdoptionClock lets the tests cut the weeks of the adoption report at known days; it returns the way back.
func SetAdoptionClock(f func() time.Time) func() {
	prev := adoptionNow
	adoptionNow = f
	return func() { adoptionNow = prev }
}
