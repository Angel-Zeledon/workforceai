package license

import (
	_ "embed"
	"sync"
)

// The vendor PUBLIC keys are compiled into the binary. They come from keys/vendor_public_keys.txt (one "kid:key" line each)
// or, for a release build, from the linker: -ldflags "-X aiworkforce/backend/internal/license.BuildKeys=kid:key". There is no
// environment variable or setting that adds a key: whoever controls the server must not be able to make it trust their own
// signature. A build with no key refuses every license (`server ctl doctor` says so).
//
//go:embed keys/vendor_public_keys.txt
var embeddedKeys string

// BuildKeys is set by the release build (-X); it wins over the embedded file when non-empty.
var BuildKeys string

var (
	vendorOnce sync.Once
	vendorKeys KeySet
	vendorErr  error
)

// VendorKeys returns the keys this build trusts.
func VendorKeys() (KeySet, error) {
	vendorOnce.Do(func() {
		src := embeddedKeys
		if BuildKeys != "" {
			src = BuildKeys
		}
		vendorKeys, vendorErr = ParseKeys(src)
	})
	return vendorKeys, vendorErr
}
