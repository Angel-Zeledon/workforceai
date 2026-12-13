package webtool

import (
	"fmt"
	"net/netip"
	"slices"
	"strings"

	"golang.org/x/net/idna"
)

// Internal is the permission of ONE organization to reach part of its private network (owner decision 2026-12-09 for
// external agents: «permitir red interna»). It is never on by default and it can never open:
//   - loopback, link-local (169.254.0.0/16, fe80::/10, which holds the cloud metadata service), unspecified, multicast,
//     reserved, documentation, NAT64 / 6to4 / Teredo ranges (they embed other addresses) or any metadata address;
//   - anything that is not RFC 1918 (10/8, 172.16/12, 192.168/16), shared address space (100.64/10) or IPv6 unique
//     local (fc00::/7 except the AWS metadata block fd00:ec2::/32).
//
// Inside those ranges an address is reachable only if it is inside one of the CIDRs, or if the request started from one
// of the listed host names.
type Internal struct {
	CIDRs []netip.Prefix
	Hosts []string // normalized names (they may look internal: erp.corp.example.local)
	Ports []int    // extra ports besides 80 and 443
}

var reachableV4 = mustPrefixes("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")

// Metadata addresses that live inside otherwise reachable ranges (Alibaba, AWS IPv6, Oracle) and link-local.
var neverReachable = mustPrefixes("100.100.100.200/32", "192.0.0.192/32", "fd00:ec2::/32", "169.254.0.0/16")

var reachableV6 = mustPrefixes("fc00::/7")

// deniedInternalPorts are services nobody should reach through an agent endpoint (databases, mail, remote access,
// container APIs).
var deniedInternalPorts = map[int]bool{
	22: true, 23: true, 25: true, 53: true, 110: true, 135: true, 139: true, 143: true, 389: true, 445: true, 465: true,
	587: true, 993: true, 995: true, 1433: true, 1521: true, 2049: true, 2375: true, 2376: true, 3306: true, 3389: true,
	5432: true, 5900: true, 6379: true, 9200: true, 11211: true, 27017: true,
}

// MaxInternalEntries bounds the allowlist.
const MaxInternalEntries = 50

// Reachable reports whether a is in a range an administrator may open at all.
func Reachable(a netip.Addr) bool {
	a = a.Unmap()
	if !a.IsValid() || a.Zone() != "" || neverReachable.contains(a) {
		return false
	}
	if a.Is4() {
		return reachableV4.contains(a)
	}
	return reachableV6.contains(a)
}

// checkAddr is CheckAddr plus the permission of the organization (host is the name the request started from, "" for an IP
// literal or an unknown origin).
func (g NetGuard) checkAddr(a netip.Addr, host string) error {
	err := CheckAddr(a)
	if err == nil || g.Internal == nil {
		return err
	}
	if !Reachable(a) {
		return err
	}
	a = a.Unmap()
	for _, p := range g.Internal.CIDRs {
		if p.Contains(a) {
			return nil
		}
	}
	if host != "" && slices.Contains(g.Internal.Hosts, strings.TrimSuffix(strings.ToLower(host), ".")) {
		return nil
	}
	return err
}

// normalizeHost is NormalizeHost, except that a name the administrator listed may look internal.
func (g NetGuard) normalizeHost(host string) (string, error) {
	h := strings.TrimSuffix(strings.ToLower(host), ".")
	if g.Internal != nil && h != "" && slices.Contains(g.Internal.Hosts, h) {
		return h, nil
	}
	return NormalizeHost(host)
}

// ParseInternal validates what the administrator typed: CIDRs (or single IPs) and host names, plus extra ports.
func ParseInternal(entries []string, ports []int) (Internal, error) {
	var in Internal
	if len(entries) > MaxInternalEntries {
		return in, fmt.Errorf("%w: too many entries", ErrBadURL)
	}
	for _, raw := range entries {
		e := strings.TrimSpace(raw)
		if e == "" {
			continue
		}
		if p, err := netip.ParsePrefix(e); err == nil {
			p = p.Masked()
			if !prefixReachable(p) {
				return in, fmt.Errorf("%w: %s", ErrBlockedAddr, e)
			}
			in.CIDRs = append(in.CIDRs, p)
			continue
		}
		if a, err := netip.ParseAddr(e); err == nil {
			a = a.Unmap()
			if !Reachable(a) {
				return in, fmt.Errorf("%w: %s", ErrBlockedAddr, e)
			}
			in.CIDRs = append(in.CIDRs, netip.PrefixFrom(a, a.BitLen()))
			continue
		}
		h, err := listedHost(e)
		if err != nil {
			return in, fmt.Errorf("%w: %s", ErrHost, e)
		}
		if !slices.Contains(in.Hosts, h) {
			in.Hosts = append(in.Hosts, h)
		}
	}
	for _, p := range ports {
		if p == 80 || p == 443 {
			continue
		}
		if p <= 0 || p > 65535 || deniedInternalPorts[p] {
			return in, fmt.Errorf("%w: %d", ErrPort, p)
		}
		if !slices.Contains(in.Ports, p) {
			in.Ports = append(in.Ports, p)
		}
	}
	if len(in.Ports) > 8 {
		return in, fmt.Errorf("%w: too many ports", ErrPort)
	}
	return in, nil
}

// prefixReachable: the whole range lies inside one reachable block and holds no metadata address.
func prefixReachable(p netip.Prefix) bool {
	if p.Addr().Is4In6() || p.Addr().Zone() != "" {
		return false
	}
	a := p.Addr()
	block := reachableV4
	minBits := 8
	if !a.Is4() {
		block, minBits = reachableV6, 7
	}
	if p.Bits() < minBits {
		return false
	}
	in := false
	for _, r := range block {
		if r.Bits() <= p.Bits() && r.Contains(a) {
			in = true
		}
	}
	if !in {
		return false
	}
	for _, n := range neverReachable {
		if n.Overlaps(p) {
			return false
		}
	}
	return true
}

// listedHost normalizes a name the administrator allows. It may look internal but never be a number or a name that
// points at the machine itself or at a metadata service.
func listedHost(s string) (string, error) {
	h := strings.TrimSuffix(strings.ToLower(strings.TrimSpace(s)), ".")
	if h == "" || strings.ContainsAny(h, "/:@%\\*? #") {
		return "", ErrHost
	}
	ascii, err := idna.Lookup.ToASCII(h)
	if err != nil || ascii == "" {
		return "", ErrHost
	}
	h = strings.TrimSuffix(strings.ToLower(ascii), ".")
	if _, err := netip.ParseAddr(h); err == nil {
		return "", ErrHost
	}
	if len(h) > 253 || !reHostChars.MatchString(h) || forbiddenHosts[h] || strings.HasSuffix(h, ".localhost") {
		return "", ErrHost
	}
	labels := strings.Split(h, ".")
	if numericTLD.MatchString(labels[len(labels)-1]) {
		return "", ErrHost
	}
	for _, l := range labels {
		if len(l) > 63 {
			return "", ErrHost
		}
	}
	return h, nil
}
