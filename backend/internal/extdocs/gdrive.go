package extdocs

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/drive"
)

// DriveAPI reads Google Drive through the Drive API v3 (files.list, changes.list, files.get, files.export) and the
// Cloud Identity Groups API with a service account that has domain-wide delegation, the way Google documents it for a
// company: the administrator authorizes the service account for read-only scopes and names one administrator
// ("sync user") that can see the shared drives and the groups.
//
//   - the index is built as the sync user;
//   - the groups of a person are read live from Cloud Identity;
//   - the check before showing a result is made AS THE PERSON: the service account acts as them and asks Drive for
//     the file. If Drive says no, it is not shown. This is the strongest check there is: Google itself answers.
type DriveAPI struct {
	ClientEmail string
	privateKey  *rsa.PrivateKey
	TokenURL    string
	SyncUser    string
	Domain      string
	LabelIDs    []string
	// Base URLs default to Google's (tests point them at a fake server).
	DriveBase    string
	IdentityBase string
	HTTP         httpDoer
	Now          func() time.Time
	// OAuth client of the people's own accounts (see gdrive_delegated.go); the URLs default to Google's.
	OAuthClientID, OAuthClientSecret          string
	OAuthAuthURL, OAuthRevokeURL, UserInfoURL string

	mu   sync.Mutex
	toks map[string]*tokenCache
}

var _ Connector = (*DriveAPI)(nil)

const (
	gDriveBase    = "https://www.googleapis.com/drive/v3"
	gIdentityBase = "https://cloudidentity.googleapis.com/v1"
	gTokenURL     = "https://oauth2.googleapis.com/token"
	scopeDrive    = "https://www.googleapis.com/auth/drive.readonly"
	scopeLabels   = "https://www.googleapis.com/auth/drive.labels.readonly"
	scopeGroups   = "https://www.googleapis.com/auth/cloud-identity.groups.readonly"
	gFolder       = "application/vnd.google-apps.folder"
)

// NewDriveAPI reads a service account key (the JSON Google gives) and the connection's settings.
func NewDriveAPI(serviceAccountJSON string, cfg Config) (*DriveAPI, error) {
	var sa struct {
		ClientEmail string `json:"client_email"`
		PrivateKey  string `json:"private_key"`
		TokenURI    string `json:"token_uri"`
	}
	if json.Unmarshal([]byte(serviceAccountJSON), &sa) != nil || sa.ClientEmail == "" || sa.PrivateKey == "" {
		return nil, ErrInvalid
	}
	blk, _ := pem.Decode([]byte(sa.PrivateKey))
	if blk == nil {
		return nil, ErrInvalid
	}
	var key *rsa.PrivateKey
	if k, err := x509.ParsePKCS8PrivateKey(blk.Bytes); err == nil {
		rk, ok := k.(*rsa.PrivateKey)
		if !ok {
			return nil, ErrInvalid
		}
		key = rk
	} else if rk, err := x509.ParsePKCS1PrivateKey(blk.Bytes); err == nil {
		key = rk
	} else {
		return nil, ErrInvalid
	}
	d := &DriveAPI{ClientEmail: sa.ClientEmail, privateKey: key, TokenURL: sa.TokenURI, SyncUser: strings.ToLower(strings.TrimSpace(cfg.SyncUser)),
		Domain: strings.ToLower(strings.TrimSpace(cfg.Domain)), LabelIDs: cfg.LabelIDs, toks: map[string]*tokenCache{}}
	if d.TokenURL == "" {
		d.TokenURL = gTokenURL
	}
	return d, nil
}

func (d *DriveAPI) driveBase() string {
	if d.DriveBase != "" {
		return strings.TrimRight(d.DriveBase, "/")
	}
	return gDriveBase
}

func (d *DriveAPI) identityBase() string {
	if d.IdentityBase != "" {
		return strings.TrimRight(d.IdentityBase, "/")
	}
	return gIdentityBase
}

func (d *DriveAPI) client() httpDoer {
	if d.HTTP != nil {
		return d.HTTP
	}
	return &http.Client{Timeout: 60 * time.Second}
}

func (d *DriveAPI) now() time.Time {
	if d.Now != nil {
		return d.Now()
	}
	return time.Now()
}

func b64(b []byte) string { return base64.RawURLEncoding.EncodeToString(b) }

// assertion builds the signed request for a token (RFC 7523) acting as sub.
func (d *DriveAPI) assertion(sub, scope string) (string, error) {
	now := d.now()
	hdr, _ := json.Marshal(map[string]string{"alg": "RS256", "typ": "JWT"})
	claims, _ := json.Marshal(map[string]any{"iss": d.ClientEmail, "sub": sub, "scope": scope, "aud": d.TokenURL, "iat": now.Unix(), "exp": now.Add(time.Hour).Unix()})
	signing := b64(hdr) + "." + b64(claims)
	sum := sha256.Sum256([]byte(signing))
	sig, err := rsa.SignPKCS1v15(rand.Reader, d.privateKey, crypto.SHA256, sum[:])
	if err != nil {
		return "", ErrInvalid
	}
	return signing + "." + b64(sig), nil
}

// token returns an access token acting as sub with the scopes.
func (d *DriveAPI) token(ctx context.Context, sub string, scopes ...string) (string, error) {
	scope := strings.Join(scopes, " ")
	k := sub + "|" + scope
	d.mu.Lock()
	defer d.mu.Unlock()
	if c := d.toks[k]; c != nil {
		if t, ok := c.get(d.now()); ok {
			return t, nil
		}
	}
	as, err := d.assertion(sub, scope)
	if err != nil {
		return "", err
	}
	form := url.Values{"grant_type": {"urn:ietf:params:oauth:grant-type:jwt-bearer"}, "assertion": {as}}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, d.TokenURL, strings.NewReader(form.Encode()))
	if err != nil {
		return "", ErrInvalid
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	resp, err := d.client().Do(req)
	if err != nil {
		return "", ErrUnavailable
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusBadRequest || resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
		return "", ErrAuth // delegation not granted for that person or those scopes, or a wrong key
	}
	if resp.StatusCode != http.StatusOK {
		return "", ErrUnavailable
	}
	var out struct {
		Access  string `json:"access_token"`
		Expires int    `json:"expires_in"`
	}
	if json.NewDecoder(resp.Body).Decode(&out) != nil || out.Access == "" {
		return "", ErrUnavailable
	}
	c := d.toks[k]
	if c == nil {
		c = &tokenCache{}
		d.toks[k] = c
	}
	c.set(out.Access, time.Duration(out.Expires)*time.Second, d.now())
	return out.Access, nil
}

func (d *DriveAPI) syncScopes() []string {
	s := []string{scopeDrive, scopeGroups}
	if len(d.LabelIDs) > 0 {
		s = append(s, scopeLabels)
	}
	return s
}

// get sends a GET acting as sub and returns the response (the caller closes it).
func (d *DriveAPI) get(ctx context.Context, sub string, scopes []string, u string) (*http.Response, error) {
	tok, err := d.token(ctx, sub, scopes...)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, u, nil)
	if err != nil {
		return nil, ErrInvalid
	}
	req.Header.Set("Authorization", "Bearer "+tok)
	resp, err := d.client().Do(req)
	if err != nil {
		return nil, ErrUnavailable
	}
	return resp, nil
}

func (d *DriveAPI) getJSON(ctx context.Context, sub string, scopes []string, u string, out any) error {
	resp, err := d.get(ctx, sub, scopes, u)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return statusErr(resp.StatusCode)
	}
	if json.NewDecoder(resp.Body).Decode(out) != nil {
		return ErrUnavailable
	}
	return nil
}

func (d *DriveAPI) syncUser() string { return d.SyncUser }

func (d *DriveAPI) Check(ctx context.Context) error {
	if d.SyncUser == "" {
		return ErrInvalid
	}
	var out struct{}
	return d.getJSON(ctx, d.SyncUser, d.syncScopes(), d.driveBase()+"/changes/startPageToken?supportsAllDrives=true", &out)
}

func (d *DriveAPI) Scopes(context.Context) ([]string, error) { return []string{"all"}, nil }

const gFields = "id,name,mimeType,webViewLink,modifiedTime,md5Checksum,version,size,trashed,parents,permissions(type,emailAddress,domain,role,deleted,allowFileDiscovery),labelInfo(labels(id))"

type gFile struct {
	ID          string    `json:"id"`
	Name        string    `json:"name"`
	MimeType    string    `json:"mimeType"`
	WebViewLink string    `json:"webViewLink"`
	Modified    time.Time `json:"modifiedTime"`
	MD5         string    `json:"md5Checksum"`
	Version     string    `json:"version"`
	Size        string    `json:"size"`
	Trashed     bool      `json:"trashed"`
	Parents     []string  `json:"parents"`
	Permissions []struct {
		Type          string `json:"type"`
		Email         string `json:"emailAddress"`
		Domain        string `json:"domain"`
		Role          string `json:"role"`
		Deleted       bool   `json:"deleted"`
		AllowDiscover *bool  `json:"allowFileDiscovery"`
	} `json:"permissions"`
	LabelInfo struct {
		Labels []struct {
			ID string `json:"id"`
		} `json:"labels"`
	} `json:"labelInfo"`
}

func (f gFile) item() Item {
	it := Item{ID: f.ID, Scope: "all", Name: f.Name, Link: f.WebViewLink, Mime: f.MimeType, Modified: f.Modified, Deleted: f.Trashed,
		Folder: f.MimeType == gFolder, ETag: f.MD5 + "/" + f.Version}
	if len(f.Parents) > 0 {
		it.ParentID = f.Parents[0]
	}
	if n := strings.TrimSpace(f.Size); n != "" {
		var v int64
		for _, c := range n {
			if c < '0' || c > '9' {
				v = 0
				break
			}
			v = v*10 + int64(c-'0')
		}
		it.Size = v
	}
	var readers []string
	for _, p := range f.Permissions {
		if p.Deleted || p.Role == "" || p.Role == "none" {
			continue
		}
		switch p.Type {
		case "user":
			readers = append(readers, UserKey(p.Email))
		case "group":
			readers = append(readers, GroupKey(p.Email))
		case "domain":
			if p.AllowDiscover == nil || *p.AllowDiscover { // «anyone in the company with the link» is not a reader of everything
				readers = append(readers, DomainKey(p.Domain))
			}
		case "anyone":
			if p.AllowDiscover == nil || *p.AllowDiscover {
				readers = append(readers, KeyAnyone)
			}
		}
	}
	it.Readers = uniq(readers)
	for _, l := range f.LabelInfo.Labels {
		it.Labels = append(it.Labels, strings.ToLower(l.ID))
	}
	it.Labels = uniq(it.Labels)
	return it
}

func (d *DriveAPI) labelParam() string {
	if len(d.LabelIDs) == 0 {
		return ""
	}
	return "&includeLabels=" + url.QueryEscape(strings.Join(d.LabelIDs, ","))
}

func (d *DriveAPI) Delta(ctx context.Context, _ string, cursor string) (DeltaPage, error) {
	sc := d.syncScopes()
	kind, rest, _ := strings.Cut(cursor, "|")
	switch kind {
	case "C": // changes since a token
		u := d.driveBase() + "/changes?pageToken=" + url.QueryEscape(rest) + "&includeItemsFromAllDrives=true&supportsAllDrives=true&includeRemoved=true&pageSize=100" +
			d.labelParam() + "&fields=" + url.QueryEscape("nextPageToken,newStartPageToken,changes(fileId,removed,file("+gFields+"))")
		var out struct {
			Next    string `json:"nextPageToken"`
			NewTok  string `json:"newStartPageToken"`
			Changes []struct {
				FileID  string `json:"fileId"`
				Removed bool   `json:"removed"`
				File    *gFile `json:"file"`
			} `json:"changes"`
		}
		if err := d.getJSON(ctx, d.SyncUser, sc, u, &out); err != nil {
			return DeltaPage{}, err
		}
		page := DeltaPage{}
		for _, c := range out.Changes {
			if c.FileID == "" {
				continue // a change of a shared drive itself
			}
			if c.Removed || c.File == nil {
				page.Items = append(page.Items, Item{ID: c.FileID, Scope: "all", Deleted: true})
				continue
			}
			page.Items = append(page.Items, c.File.item())
		}
		switch {
		case out.Next != "":
			page.Next = "C|" + out.Next
		case out.NewTok != "":
			page.Final = "C|" + out.NewTok
		default:
			return DeltaPage{}, ErrUnavailable
		}
		return page, nil
	default: // the first, full round: list everything, remembering where the changes start
		start := ""
		listTok := ""
		if kind == "L" {
			listTok, start, _ = strings.Cut(rest, "|")
		} else {
			var st struct {
				Token string `json:"startPageToken"`
			}
			if err := d.getJSON(ctx, d.SyncUser, sc, d.driveBase()+"/changes/startPageToken?supportsAllDrives=true", &st); err != nil {
				return DeltaPage{}, err
			}
			start = st.Token // taken BEFORE the listing: what changes while it runs is picked up by the next round
		}
		if start == "" {
			return DeltaPage{}, ErrUnavailable
		}
		u := d.driveBase() + "/files?corpora=allDrives&includeItemsFromAllDrives=true&supportsAllDrives=true&pageSize=100&q=" + url.QueryEscape("trashed=false") +
			d.labelParam() + "&fields=" + url.QueryEscape("nextPageToken,files("+gFields+")")
		if listTok != "" {
			u += "&pageToken=" + url.QueryEscape(listTok)
		}
		var out struct {
			Next  string  `json:"nextPageToken"`
			Files []gFile `json:"files"`
		}
		if err := d.getJSON(ctx, d.SyncUser, sc, u, &out); err != nil {
			return DeltaPage{}, err
		}
		page := DeltaPage{}
		for _, f := range out.Files {
			page.Items = append(page.Items, f.item())
		}
		if out.Next != "" {
			page.Next = "L|" + out.Next + "|" + start
		} else {
			page.Final = "C|" + start
		}
		return page, nil
	}
}

func (d *DriveAPI) fileURL(id, fields string) string {
	return d.driveBase() + "/files/" + url.PathEscape(id) + "?supportsAllDrives=true" + d.labelParam() + "&fields=" + url.QueryEscape(fields)
}

func (d *DriveAPI) Item(ctx context.Context, id string) (Item, error) {
	var f gFile
	if err := d.getJSON(ctx, d.SyncUser, d.syncScopes(), d.fileURL(id, gFields), &f); err != nil {
		return Item{}, err
	}
	if f.Trashed {
		return Item{}, ErrGone
	}
	return f.item(), nil
}

func (d *DriveAPI) Readers(ctx context.Context, id string) ([]string, error) {
	it, err := d.Item(ctx, id)
	if err != nil {
		return nil, err
	}
	return it.Readers, nil
}

func (d *DriveAPI) Content(ctx context.Context, it Item) (string, error) {
	name := it.Name
	var u string
	switch it.Mime {
	case "application/vnd.google-apps.document", "application/vnd.google-apps.presentation":
		u = d.driveBase() + "/files/" + url.PathEscape(it.ID) + "/export?mimeType=" + url.QueryEscape("text/plain")
		name += ".txt"
	case "application/vnd.google-apps.spreadsheet":
		u = d.driveBase() + "/files/" + url.PathEscape(it.ID) + "/export?mimeType=" + url.QueryEscape("text/csv")
		name += ".csv"
	default:
		if strings.HasPrefix(it.Mime, "application/vnd.google-apps.") || it.Size > MaxDownload {
			return "", nil
		}
		u = d.driveBase() + "/files/" + url.PathEscape(it.ID) + "?alt=media&supportsAllDrives=true"
	}
	resp, err := d.get(ctx, d.SyncUser, d.syncScopes(), u)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", statusErr(resp.StatusCode)
	}
	data, ok, err := readCapped(resp.Body, MaxDownload)
	if err != nil {
		return "", ErrUnavailable
	}
	if !ok {
		return "", nil
	}
	x := drive.Extract(name, data, drive.MaxIndexChars)
	if !x.Extracted {
		return "", nil
	}
	return x.Text, nil
}

func (d *DriveAPI) Identity(ctx context.Context, email string) (Identity, error) {
	email = strings.ToLower(strings.TrimSpace(email))
	_, dom, ok := strings.Cut(email, "@")
	if !ok || dom == "" || d.Domain != "" && dom != d.Domain {
		return Identity{}, ErrGone // not a person of the company's Workspace
	}
	keys := []string{UserKey(email), DomainKey(dom), KeyAnyone}
	q := "member_key_id == '" + strings.ReplaceAll(email, "'", "") + "' && 'cloudidentity.googleapis.com/groups.discussion_forum' in labels"
	next := ""
	for i := 0; i < maxPages; i++ {
		u := d.identityBase() + "/groups/-/memberships:searchTransitiveGroups?pageSize=200&query=" + url.QueryEscape(q)
		if next != "" {
			u += "&pageToken=" + url.QueryEscape(next)
		}
		var out struct {
			Memberships []struct {
				GroupKey struct {
					ID string `json:"id"`
				} `json:"groupKey"`
			} `json:"memberships"`
			Next string `json:"nextPageToken"`
		}
		if err := d.getJSON(ctx, d.SyncUser, d.syncScopes(), u, &out); err != nil {
			return Identity{}, err
		}
		for _, m := range out.Memberships {
			if m.GroupKey.ID != "" {
				keys = append(keys, GroupKey(m.GroupKey.ID))
			}
		}
		if next = out.Next; next == "" {
			break
		}
	}
	return Identity{Keys: uniq(lowerAll(keys))}, nil
}

// CanRead asks Drive as the person. A file the person cannot open, or that is in the trash, is a no.
func (d *DriveAPI) CanRead(ctx context.Context, id, email string, _ Identity) (bool, error) {
	email = strings.ToLower(strings.TrimSpace(email))
	resp, err := d.get(ctx, email, []string{scopeDrive}, d.fileURL(id, "id,trashed"))
	if err != nil {
		return false, err
	}
	defer resp.Body.Close()
	switch resp.StatusCode {
	case http.StatusOK:
		var f struct {
			Trashed bool `json:"trashed"`
		}
		if json.NewDecoder(resp.Body).Decode(&f) != nil {
			return false, ErrUnavailable
		}
		if f.Trashed {
			return false, ErrGone
		}
		return true, nil
	case http.StatusNotFound:
		return false, ErrGone
	case http.StatusForbidden, http.StatusUnauthorized:
		return false, nil
	default:
		return false, ErrUnavailable
	}
}
