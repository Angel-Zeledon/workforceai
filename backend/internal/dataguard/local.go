package dataguard

import (
	"os"
	"slices"
	"strings"

	"aiworkforce/backend/internal/onprem"
)

// selfHosted are the model servers the customer runs itself (same ids as the runtime's providers.SELF_HOSTED).
var selfHosted = []string{"vllm", "ollama", "lmstudio", "tgi"}

// localEmbedEndpoint: the company-wide embeddings provider is a self-hosted server AND its address is inside the customer's
// perimeter. Only then does it satisfy zero retention without an attestation and get the install's own region. A self-hosted
// id pointed at a public address is just somebody's server: it needs the attestation and a declared region like any other.
func localEmbedEndpoint(provider string) bool {
	if !slices.Contains(selfHosted, provider) || strings.ToLower(strings.TrimSpace(os.Getenv("EMBEDDINGS_PROVIDER"))) != provider {
		return false
	}
	return onprem.IsPrivateHost(onprem.HostOf(os.Getenv("EMBEDDINGS_BASE_URL")))
}

// localRegion is where a local provider runs: PROVIDER_REGION_<ID>, else ON_PREM_REGION, else "onprem". The last one is not
// in the closed list of regions a company can pick, so a region rule is only satisfied when the operator says where the
// data center is.
func localRegion(provider string) string {
	if r := strings.ToLower(strings.TrimSpace(os.Getenv("PROVIDER_REGION_" + strings.ToUpper(provider)))); r != "" {
		return r
	}
	if r := strings.ToLower(strings.TrimSpace(os.Getenv("ON_PREM_REGION"))); r != "" {
		return r
	}
	return "onprem"
}
