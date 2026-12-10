package extagents

import (
	"context"
	"encoding/json"
	"net/url"
	"strings"
)

// Discovery: an A2A agent card (the public description an agent publishes, usually at /.well-known/agent-card.json) says
// the name, the provider, where the agent answers and what it can do (its skills). Importing it fills the registration;
// nothing is registered until a person completes and sends it.

// Draft is what a card gives to the registration wizard.
type Draft struct {
	Name        string  `json:"name"`
	Platform    string  `json:"platform"`
	Purpose     string  `json:"purpose"`
	Version     string  `json:"version"`
	CardURL     string  `json:"card_url"`
	EndpointURL string  `json:"endpoint_url"`
	AuthKind    string  `json:"auth_kind"`   // what the card announces (a suggestion)
	AuthHeader  string  `json:"auth_header"` // for the header kind
	Skills      []Skill `json:"skills"`
}

// WellKnownCard is where agents publish their card.
const WellKnownCard = "/.well-known/agent-card.json"

// CardAddress completes the address a person pasted: a bare site gets the well-known path.
func CardAddress(raw string) string {
	raw = strings.TrimSpace(raw)
	u, err := url.Parse(raw)
	if err != nil || u.Host == "" {
		return raw
	}
	if p := strings.Trim(u.Path, "/"); p == "" {
		u.Path = WellKnownCard
		u.RawQuery = ""
		return u.String()
	}
	return raw
}

// ParseCard reads an A2A agent card (versions 0.2 and 0.3: url + skills; interfaces when url is missing).
func ParseCard(b []byte) (Draft, error) {
	var c struct {
		Name        string `json:"name"`
		Description string `json:"description"`
		Version     string `json:"version"`
		URL         string `json:"url"`
		Provider    struct {
			Organization string `json:"organization"`
		} `json:"provider"`
		Interfaces []struct {
			URL       string `json:"url"`
			Transport string `json:"transport"`
		} `json:"additionalInterfaces"`
		Skills []struct {
			ID          string   `json:"id"`
			Name        string   `json:"name"`
			Description string   `json:"description"`
			Tags        []string `json:"tags"`
		} `json:"skills"`
		Security map[string]struct {
			Type   string `json:"type"`
			Scheme string `json:"scheme"`
			In     string `json:"in"`
			Name   string `json:"name"`
		} `json:"securitySchemes"`
	}
	if err := json.Unmarshal(b, &c); err != nil {
		return Draft{}, invalid("that address does not answer with an agent card")
	}
	d := Draft{Name: Summary(c.Name, NameMax), Purpose: Summary(c.Description, 600), Version: Summary(c.Version, 40),
		Platform: Summary(c.Provider.Organization, PlatformMax), EndpointURL: strings.TrimSpace(c.URL), AuthKind: AuthNone, Skills: []Skill{}}
	if d.EndpointURL == "" {
		for _, i := range c.Interfaces {
			if t := strings.ToUpper(i.Transport); t == "JSONRPC" || t == "" {
				d.EndpointURL = strings.TrimSpace(i.URL)
				break
			}
		}
	}
	if d.Name == "" || d.EndpointURL == "" {
		return Draft{}, invalid("the agent card has no name or no address to call")
	}
	for _, k := range c.Skills {
		tags := []string{}
		for _, t := range k.Tags {
			if len(tags) < 10 {
				tags = append(tags, Summary(t, 40))
			}
		}
		sk := Skill{ID: Summary(k.ID, 80), Name: Summary(k.Name, 120), Description: Summary(k.Description, 400), Tags: tags}
		if sk.ID == "" {
			sk.ID = sk.Name
		}
		if sk.ID != "" && len(d.Skills) < MaxSkills {
			d.Skills = append(d.Skills, sk)
		}
	}
	for _, sc := range c.Security { // the first scheme we can use
		switch {
		case strings.EqualFold(sc.Type, "http") && strings.EqualFold(sc.Scheme, "bearer"):
			d.AuthKind = AuthBearer
		case strings.EqualFold(sc.Type, "apiKey") && strings.EqualFold(sc.In, "header") && validAuthHeader(sc.Name):
			d.AuthKind, d.AuthHeader = AuthHeader, sc.Name
		}
		if d.AuthKind != AuthNone {
			break
		}
	}
	return d, nil
}

// Discover fetches an agent card and returns the draft of the registration.
func (s *Service) Discover(ctx context.Context, rawURL string) (Draft, error) {
	return s.DiscoverFor(ctx, "", rawURL)
}

// DiscoverFor is Discover for an organization (it may have allowed part of its internal network).
func (s *Service) DiscoverFor(ctx context.Context, org, rawURL string) (Draft, error) {
	addr := CardAddress(rawURL)
	if err := s.checkURL(ctx, org, addr); err != nil {
		return Draft{}, invalid("the address of the agent card is not valid or is not public")
	}
	f, ok := s.c.Transport.(Fetcher)
	if !ok {
		return Draft{}, ErrUnavailable
	}
	b, err := f.Get(OrgContext(ctx, org), addr)
	if err != nil {
		return Draft{}, invalid("the agent card could not be read; check the address")
	}
	d, err := ParseCard(b)
	if err != nil {
		return Draft{}, err
	}
	d.CardURL = addr
	return d, nil
}
