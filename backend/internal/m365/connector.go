package m365

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"
)

// TokenURL is where the bot gets its own token to call the Bot Connector (client credentials, scope api.botframework.com).
const TokenURL = "https://login.microsoftonline.com/botframework.com/oauth2/v2.0/token"

// ErrServiceHost: the service URL of an activity is not a Microsoft host. The bot token is only ever sent to Microsoft.
var ErrServiceHost = errors.New("m365: the service URL is not a Microsoft Bot Connector host")

// serviceHostSuffixes are the hosts Teams (public, GCC, DoD and sovereign clouds) posts activities from.
var serviceHostSuffixes = []string{".trafficmanager.net", ".botframework.com", ".botframework.azure.us", ".teams.microsoft.com",
	".teams.microsoft.us", ".microsoft.com", ".azure.us", ".msft.net", ".microsoftonline.com"}

// Connector is the outbound side: the replies of the bot to Teams. The access token is cached until it is about to expire.
type Connector struct {
	HC        *http.Client
	AppID     string
	AppSecret string
	TokenURL  string // default TokenURL
	// AnyServiceHost lets tests point the connector at a local server. Never set in production.
	AnyServiceHost bool
	Now            func() time.Time

	mu      sync.Mutex
	token   string
	expires time.Time
}

func (c *Connector) now() time.Time {
	if c.Now != nil {
		return c.Now()
	}
	return time.Now()
}

func (c *Connector) client() *http.Client {
	if c.HC != nil {
		return c.HC
	}
	return &http.Client{Timeout: 20 * time.Second}
}

// CheckServiceURL accepts only an https URL on a Microsoft host.
func (c *Connector) CheckServiceURL(raw string) (*url.URL, error) {
	u, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || u.Host == "" {
		return nil, ErrServiceHost
	}
	if c.AnyServiceHost {
		return u, nil
	}
	if u.Scheme != "https" || u.User != nil {
		return nil, ErrServiceHost
	}
	h := strings.ToLower(u.Hostname())
	for _, s := range serviceHostSuffixes {
		if strings.HasSuffix(h, s) {
			return u, nil
		}
	}
	return nil, ErrServiceHost
}

func (c *Connector) accessToken(ctx context.Context) (string, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.token != "" && c.now().Before(c.expires.Add(-time.Minute)) {
		return c.token, nil
	}
	if c.AppID == "" || c.AppSecret == "" {
		return "", errors.New("m365: the bot has no application id or secret")
	}
	form := url.Values{"grant_type": {"client_credentials"}, "client_id": {c.AppID}, "client_secret": {c.AppSecret},
		"scope": {"https://api.botframework.com/.default"}}
	tu := c.TokenURL
	if tu == "" {
		tu = TokenURL
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, tu, strings.NewReader(form.Encode()))
	if err != nil {
		return "", err
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	resp, err := c.client().Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<16))
	var out struct {
		AccessToken string `json:"access_token"`
		ExpiresIn   int    `json:"expires_in"`
	}
	if resp.StatusCode != http.StatusOK || json.Unmarshal(body, &out) != nil || out.AccessToken == "" {
		return "", fmt.Errorf("m365: the bot token request failed (HTTP %d)", resp.StatusCode)
	}
	c.token, c.expires = out.AccessToken, c.now().Add(time.Duration(out.ExpiresIn)*time.Second)
	return c.token, nil
}

func (c *Connector) call(ctx context.Context, method, serviceURL, path string, body any) ([]byte, error) {
	base, err := c.CheckServiceURL(serviceURL)
	if err != nil {
		return nil, err
	}
	tok, err := c.accessToken(ctx)
	if err != nil {
		return nil, err
	}
	var rd io.Reader
	if body != nil {
		b, _ := json.Marshal(body)
		rd = bytes.NewReader(b)
	}
	u := strings.TrimRight(base.String(), "/") + path
	req, err := http.NewRequestWithContext(ctx, method, u, rd)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+tok)
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	resp, err := c.client().Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if resp.StatusCode/100 != 2 {
		return raw, fmt.Errorf("m365: the Bot Connector answered HTTP %d", resp.StatusCode)
	}
	return raw, nil
}

// Send writes an activity into a conversation (a reply to replyTo when given) and returns the id Teams gave it.
func (c *Connector) Send(ctx context.Context, serviceURL, conversation, replyTo string, activity map[string]any) (string, error) {
	path := "/v3/conversations/" + url.PathEscape(conversation) + "/activities"
	if replyTo != "" {
		path += "/" + url.PathEscape(replyTo)
	}
	raw, err := c.call(ctx, http.MethodPost, serviceURL, path, activity)
	if err != nil {
		return "", err
	}
	var out struct {
		ID string `json:"id"`
	}
	_ = json.Unmarshal(raw, &out)
	return out.ID, nil
}

// Update replaces an activity we sent (the approval card once it is decided).
func (c *Connector) Update(ctx context.Context, serviceURL, conversation, activityID string, activity map[string]any) error {
	_, err := c.call(ctx, http.MethodPut, serviceURL, "/v3/conversations/"+url.PathEscape(conversation)+"/activities/"+url.PathEscape(activityID), activity)
	return err
}

// Roster is one person of a conversation, as Teams describes them.
type Roster struct {
	ID, Name, Email, UPN, AADObjectID string
}

// Member reads the e-mail Microsoft asserts for a person of the conversation.
func (c *Connector) Member(ctx context.Context, serviceURL, conversation, userID string) (Roster, error) {
	raw, err := c.call(ctx, http.MethodGet, serviceURL, "/v3/conversations/"+url.PathEscape(conversation)+"/members/"+url.PathEscape(userID), nil)
	if err != nil {
		return Roster{}, err
	}
	var m struct {
		ID                string `json:"id"`
		Name              string `json:"name"`
		Email             string `json:"email"`
		UserPrincipalName string `json:"userPrincipalName"`
		AADObjectID       string `json:"objectId"`
	}
	if json.Unmarshal(raw, &m) != nil {
		return Roster{}, errors.New("m365: unreadable roster answer")
	}
	return Roster{ID: m.ID, Name: m.Name, Email: m.Email, UPN: m.UserPrincipalName, AADObjectID: m.AADObjectID}, nil
}
