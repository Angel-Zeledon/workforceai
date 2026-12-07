package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// Config is the connector's own file. The list of internal MCP addresses it may reach lives HERE, written by the
// company's IT: the platform cannot add to it, and a request for any other address is refused before it leaves.
type Config struct {
	Server       string   `json:"server"`        // https://host/api/v1
	ConnectorID  string   `json:"connector_id"`  // given at enrolment
	Credential   string   `json:"credential"`    // long-lived, given at enrolment; replaced when the platform rotates it
	Allow        []string `json:"allow"`         // exact MCP addresses (scheme://host[:port]/path)
	InsecureHTTP bool     `json:"insecure_http"` // lab only: lets Server be plain http
}

var errNoConfig = errors.New("config not found")

func loadConfig(path string) (Config, error) {
	var c Config
	b, err := os.ReadFile(path)
	if err != nil {
		if os.IsNotExist(err) {
			return c, errNoConfig
		}
		return c, err
	}
	if err := json.Unmarshal(b, &c); err != nil {
		return c, fmt.Errorf("the file %s is not valid: %w", path, err)
	}
	return c, nil
}

// saveConfig writes the file atomically with owner-only permissions (it holds the credential).
func saveConfig(path string, c Config) error {
	b, err := json.MarshalIndent(c, "", "  ")
	if err != nil {
		return err
	}
	if dir := filepath.Dir(path); dir != "." {
		if err := os.MkdirAll(dir, 0o700); err != nil {
			return err
		}
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, append(b, '\n'), 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}

// normURL returns the canonical form of an MCP address, or an error when it cannot be one: http or https, a host,
// no credentials, no query, no fragment. Scheme and host are lower-cased, a default port is dropped and an empty
// path is "/". Anything else (a trailing slash, a different path) is a different address.
func normURL(raw string) (string, error) {
	raw = strings.TrimSpace(raw)
	u, err := url.Parse(raw)
	switch {
	case raw == "" || err != nil || u.Host == "" || u.Opaque != "":
		return "", errors.New("the address must be complete, like http://erp.internal:8080/mcp")
	case u.Scheme != "http" && u.Scheme != "https":
		return "", errors.New("the address must start with http:// or https://")
	case u.User != nil:
		return "", errors.New("the address must not carry a user or password")
	case u.RawQuery != "" || u.Fragment != "" || strings.Contains(raw, "?") || strings.Contains(raw, "#"):
		return "", errors.New("the address must not have a query or a fragment")
	}
	host := strings.ToLower(u.Hostname())
	port := u.Port()
	if (u.Scheme == "http" && port == "80") || (u.Scheme == "https" && port == "443") {
		port = ""
	}
	if port != "" {
		host = host + ":" + port
	}
	if strings.Contains(u.Hostname(), ":") { // IPv6 literal
		host = "[" + strings.ToLower(u.Hostname()) + "]"
		if port != "" {
			host += ":" + port
		}
	}
	p := u.EscapedPath()
	if p == "" {
		p = "/"
	}
	return u.Scheme + "://" + host + p, nil
}

// allowed reports whether raw is exactly one of the configured addresses.
func (c Config) allowed(raw string) bool {
	n, err := normURL(raw)
	if err != nil {
		return false
	}
	for _, a := range c.Allow {
		if an, err := normURL(a); err == nil && an == n {
			return true
		}
	}
	return false
}

func (c *Config) addAllow(raw string) error {
	n, err := normURL(raw)
	if err != nil {
		return err
	}
	for _, a := range c.Allow {
		if a == n {
			return nil
		}
	}
	c.Allow = append(c.Allow, n)
	sort.Strings(c.Allow)
	return nil
}

func (c *Config) removeAllow(raw string) bool {
	n, err := normURL(raw)
	if err != nil {
		n = raw
	}
	out := c.Allow[:0]
	removed := false
	for _, a := range c.Allow {
		if a == n {
			removed = true
			continue
		}
		out = append(out, a)
	}
	c.Allow = out
	return removed
}

// serverBase validates the platform address: https (plain http only when the file says insecure_http, for a lab).
func (c Config) serverBase() (string, error) {
	u, err := url.Parse(strings.TrimSpace(c.Server))
	if err != nil || u.Host == "" || (u.Scheme != "https" && !(u.Scheme == "http" && c.InsecureHTTP)) {
		return "", errors.New("the platform address must start with https://")
	}
	return strings.TrimRight(u.String(), "/"), nil
}
