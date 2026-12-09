package extdocs

import (
	"context"
	"encoding/json"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/drive"
)

// Graph reads SharePoint and OneDrive through Microsoft Graph (https://learn.microsoft.com/graph/api/driveitem-delta,
// .../driveitem-list-permissions, .../driveitem-extractsensitivitylabels) with the application permissions the
// company's administrator granted to the app it registered (Sites.Read.All, Files.Read.All, GroupMember.Read.All,
// User.Read.All): client credentials, no person's password.
//
// Limit: Graph lists SharePoint's own site groups (Members, Owners, Visitors) without their members. A document shared
// only through such a group is not shown to anybody but the people named directly or through a Microsoft 365 / Entra
// group: it fails closed.
type Graph struct {
	TenantID     string
	ClientID     string
	ClientSecret string
	SiteIDs      []string
	DriveIDs     []string
	// Base and AuthBase default to Microsoft's (tests point them at a fake server).
	Base     string
	AuthBase string
	HTTP     httpDoer
	Now      func() time.Time

	mu  sync.Mutex
	tok tokenCache
}

var _ Connector = (*Graph)(nil)

const (
	graphBase     = "https://graph.microsoft.com/v1.0"
	graphAuthBase = "https://login.microsoftonline.com"
	// the documented preferences that make a delta report sharing changes and deletions as such
	graphPrefer = "deltashowremovedasdeleted, deltatraversepermissiongated, hierarchicalsharing"
)

func (g *Graph) base() string {
	if g.Base != "" {
		return strings.TrimRight(g.Base, "/")
	}
	return graphBase
}

func (g *Graph) client() httpDoer {
	if g.HTTP != nil {
		return g.HTTP
	}
	return &http.Client{Timeout: 60 * time.Second}
}

func (g *Graph) now() time.Time {
	if g.Now != nil {
		return g.Now()
	}
	return time.Now()
}

// token returns an application token (cached until a minute before it expires).
func (g *Graph) token(ctx context.Context, force bool) (string, error) {
	g.mu.Lock()
	defer g.mu.Unlock()
	if !force {
		if t, ok := g.tok.get(g.now()); ok {
			return t, nil
		}
	}
	base := g.AuthBase
	if base == "" {
		base = graphAuthBase
	}
	form := url.Values{"client_id": {g.ClientID}, "client_secret": {g.ClientSecret}, "grant_type": {"client_credentials"}, "scope": {"https://graph.microsoft.com/.default"}}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, strings.TrimRight(base, "/")+"/"+url.PathEscape(g.TenantID)+"/oauth2/v2.0/token", strings.NewReader(form.Encode()))
	if err != nil {
		return "", ErrInvalid
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	resp, err := g.client().Do(req)
	if err != nil {
		return "", ErrUnavailable
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusBadRequest || resp.StatusCode == http.StatusUnauthorized {
		return "", ErrAuth // wrong tenant, application or secret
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
	g.tok.set(out.Access, time.Duration(out.Expires)*time.Second, g.now())
	return out.Access, nil
}

// do sends an authorized request; one 401 refreshes the token and tries again.
func (g *Graph) do(ctx context.Context, method, u string, prefer string, body []byte) (*http.Response, error) {
	for attempt := 0; ; attempt++ {
		tok, err := g.token(ctx, attempt > 0)
		if err != nil {
			return nil, err
		}
		var rd *strings.Reader
		if body != nil {
			rd = strings.NewReader(string(body))
		}
		var req *http.Request
		if rd != nil {
			req, err = http.NewRequestWithContext(ctx, method, u, rd)
		} else {
			req, err = http.NewRequestWithContext(ctx, method, u, nil)
		}
		if err != nil {
			return nil, ErrInvalid
		}
		req.Header.Set("Authorization", "Bearer "+tok)
		req.Header.Set("Accept", "application/json")
		if body != nil {
			req.Header.Set("Content-Type", "application/json")
		}
		if prefer != "" {
			req.Header.Set("Prefer", prefer)
		}
		resp, err := g.client().Do(req)
		if err != nil {
			return nil, ErrUnavailable
		}
		if resp.StatusCode == http.StatusUnauthorized && attempt == 0 {
			resp.Body.Close()
			continue
		}
		return resp, nil
	}
}

// getJSON reads one JSON document.
func (g *Graph) getJSON(ctx context.Context, u, prefer string, out any) error {
	resp, err := g.do(ctx, http.MethodGet, u, prefer, nil)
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

// pages follows @odata.nextLink (only links on the same host) and calls fn with each page's value.
func (g *Graph) pages(ctx context.Context, first string, fn func(raw json.RawMessage) error) error {
	next := first
	for i := 0; next != "" && i < maxPages; i++ {
		var page struct {
			Value json.RawMessage `json:"value"`
			Next  string          `json:"@odata.nextLink"`
		}
		if err := g.getJSON(ctx, next, "", &page); err != nil {
			return err
		}
		if err := fn(page.Value); err != nil {
			return err
		}
		next = ""
		if page.Next != "" && strings.HasPrefix(page.Next, g.base()) {
			next = page.Next
		}
	}
	return nil
}

func (g *Graph) Check(ctx context.Context) error {
	if _, err := g.token(ctx, true); err != nil {
		return err
	}
	var out struct{}
	return g.getJSON(ctx, g.base()+"/sites?search=*&$top=1", "", &out)
}

func (g *Graph) Scopes(ctx context.Context) ([]string, error) {
	drives := append([]string(nil), g.DriveIDs...)
	sites := g.SiteIDs
	if len(sites) == 0 {
		err := g.pages(ctx, g.base()+"/sites?search=*", func(raw json.RawMessage) error {
			var v []struct {
				ID string `json:"id"`
			}
			if json.Unmarshal(raw, &v) != nil {
				return ErrUnavailable
			}
			for _, s := range v {
				sites = append(sites, s.ID)
			}
			return nil
		})
		if err != nil {
			return nil, err
		}
	}
	for _, s := range sites {
		err := g.pages(ctx, g.base()+"/sites/"+url.PathEscape(s)+"/drives", func(raw json.RawMessage) error {
			var v []struct {
				ID string `json:"id"`
			}
			if json.Unmarshal(raw, &v) != nil {
				return ErrUnavailable
			}
			for _, d := range v {
				drives = append(drives, d.ID)
			}
			return nil
		})
		if err == ErrGone {
			continue // a site that was removed since the administrator chose it
		}
		if err != nil {
			return nil, err
		}
	}
	return uniq(drives), nil
}

// graphItem is the part of a driveItem we read.
type graphItem struct {
	ID       string    `json:"id"`
	Name     string    `json:"name"`
	WebURL   string    `json:"webUrl"`
	ETag     string    `json:"eTag"`
	CTag     string    `json:"cTag"`
	Size     int64     `json:"size"`
	Modified time.Time `json:"lastModifiedDateTime"`
	File     *struct {
		MimeType string `json:"mimeType"`
	} `json:"file"`
	Folder    json.RawMessage `json:"folder"`
	Deleted   json.RawMessage `json:"deleted"`
	ParentRef struct {
		ID      string `json:"id"`
		DriveID string `json:"driveId"`
	} `json:"parentReference"`
}

// ref composes the id of a document: "<drive>:<item>".
func graphRef(drive, item string) string { return drive + ":" + item }

func splitRef(id string) (driveID, itemID string, ok bool) {
	driveID, itemID, ok = strings.Cut(id, ":")
	return driveID, itemID, ok && driveID != "" && itemID != ""
}

func (g *Graph) toItem(scope string, gi graphItem) Item {
	it := Item{ID: graphRef(scope, gi.ID), Scope: scope, Name: gi.Name, Link: gi.WebURL, ETag: gi.CTag, Size: gi.Size, Modified: gi.Modified,
		Deleted: len(gi.Deleted) > 0 && string(gi.Deleted) != "null", Folder: len(gi.Folder) > 0 && string(gi.Folder) != "null"}
	if it.ETag == "" {
		it.ETag = gi.ETag
	}
	if gi.ParentRef.ID != "" {
		it.ParentID = graphRef(scope, gi.ParentRef.ID)
	}
	if gi.File != nil {
		it.Mime = gi.File.MimeType
	}
	return it
}

const graphSelect = "$select=id,name,webUrl,eTag,cTag,size,lastModifiedDateTime,file,folder,deleted,parentReference"

func (g *Graph) Delta(ctx context.Context, scope, cursor string) (DeltaPage, error) {
	u := cursor
	if u == "" || !strings.HasPrefix(u, g.base()) {
		u = g.base() + "/drives/" + url.PathEscape(scope) + "/root/delta?" + graphSelect
	}
	var page struct {
		Value []graphItem `json:"value"`
		Next  string      `json:"@odata.nextLink"`
		Delta string      `json:"@odata.deltaLink"`
	}
	if err := g.getJSON(ctx, u, graphPrefer, &page); err != nil {
		return DeltaPage{}, err
	}
	out := DeltaPage{}
	for _, gi := range page.Value {
		it := g.toItem(scope, gi)
		if !it.Deleted && !it.Folder {
			if err := g.enrich(ctx, &it); err != nil {
				if err == ErrGone {
					continue // deleted between the delta and now: the next round reports it
				}
				return DeltaPage{}, err
			}
		}
		out.Items = append(out.Items, it)
	}
	if page.Next != "" && strings.HasPrefix(page.Next, g.base()) {
		out.Next = page.Next
	} else {
		out.Final = page.Delta
		if out.Final == "" || !strings.HasPrefix(out.Final, g.base()) {
			return DeltaPage{}, ErrUnavailable // a round that does not end in a delta link cannot be continued
		}
	}
	return out, nil
}

// enrich reads the readers and the sensitivity labels of a file.
func (g *Graph) enrich(ctx context.Context, it *Item) error {
	r, err := g.Readers(ctx, it.ID)
	if err != nil {
		return err
	}
	it.Readers = r
	l, err := g.labels(ctx, it.ID)
	if err != nil {
		return err
	}
	it.Labels = l
	return nil
}

func (g *Graph) Item(ctx context.Context, id string) (Item, error) {
	d, i, ok := splitRef(id)
	if !ok {
		return Item{}, ErrGone
	}
	var gi graphItem
	if err := g.getJSON(ctx, g.base()+"/drives/"+url.PathEscape(d)+"/items/"+url.PathEscape(i)+"?"+graphSelect, "", &gi); err != nil {
		return Item{}, err
	}
	it := g.toItem(d, gi)
	if !it.Folder {
		if err := g.enrich(ctx, &it); err != nil {
			return Item{}, err
		}
	}
	return it, nil
}

type graphIdentity struct {
	ID          string `json:"id"`
	Email       string `json:"email"`
	LoginName   string `json:"loginName"`
	DisplayName string `json:"displayName"`
}

func (i graphIdentity) keys(group bool) []string {
	var out []string
	add := func(k, v string) {
		if v = strings.TrimSpace(v); v != "" {
			if group {
				out = append(out, GroupKey(v))
			} else {
				out = append(out, k+strings.ToLower(v))
			}
		}
	}
	add("user:", i.ID)
	add("user:", i.Email)
	if _, after, ok := strings.Cut(i.LoginName, "|"); ok { // SharePoint login names: i:0#.f|membership|ana@empresa.com
		if at := strings.LastIndex(after, "|"); at >= 0 {
			after = after[at+1:]
		}
		if strings.Contains(after, "@") {
			add("user:", after)
		}
	}
	return out
}

type graphPermission struct {
	Roles []string `json:"roles"`
	Link  *struct {
		Scope string `json:"scope"`
	} `json:"link"`
	GrantedToV2 *struct {
		User      *graphIdentity `json:"user"`
		SiteUser  *graphIdentity `json:"siteUser"`
		Group     *graphIdentity `json:"group"`
		SiteGroup *graphIdentity `json:"siteGroup"`
	} `json:"grantedToV2"`
	GrantedToIdentitiesV2 []struct {
		User      *graphIdentity `json:"user"`
		SiteUser  *graphIdentity `json:"siteUser"`
		Group     *graphIdentity `json:"group"`
		SiteGroup *graphIdentity `json:"siteGroup"`
	} `json:"grantedToIdentitiesV2"`
}

// readersOf maps the permissions of a driveItem to principal keys. A sharing link with scope «users» lists its people
// in grantedToIdentitiesV2; «organization» is everybody of the directory; «anonymous» is anybody.
func readersOf(perms []graphPermission) []string {
	var keys []string
	for _, p := range perms {
		if len(p.Roles) == 0 {
			continue
		}
		if p.Link != nil {
			switch p.Link.Scope {
			case "anonymous":
				keys = append(keys, KeyAnyone)
			case "organization":
				keys = append(keys, KeyOrg)
			}
		}
		type who = struct {
			User      *graphIdentity `json:"user"`
			SiteUser  *graphIdentity `json:"siteUser"`
			Group     *graphIdentity `json:"group"`
			SiteGroup *graphIdentity `json:"siteGroup"`
		}
		var all []who
		if p.GrantedToV2 != nil {
			all = append(all, *p.GrantedToV2)
		}
		all = append(all, p.GrantedToIdentitiesV2...)
		for _, w := range all {
			if w.User != nil {
				keys = append(keys, w.User.keys(false)...)
			}
			if w.SiteUser != nil {
				keys = append(keys, w.SiteUser.keys(false)...)
			}
			if w.Group != nil {
				keys = append(keys, w.Group.keys(true)...)
			}
			// SiteGroup: its members are not listed by Graph. Nobody is let in through it (fails closed).
		}
	}
	return uniq(keys)
}

func (g *Graph) Readers(ctx context.Context, id string) ([]string, error) {
	d, i, ok := splitRef(id)
	if !ok {
		return nil, ErrGone
	}
	var perms []graphPermission
	err := g.pages(ctx, g.base()+"/drives/"+url.PathEscape(d)+"/items/"+url.PathEscape(i)+"/permissions", func(raw json.RawMessage) error {
		var v []graphPermission
		if json.Unmarshal(raw, &v) != nil {
			return ErrUnavailable
		}
		perms = append(perms, v...)
		return nil
	})
	if err != nil {
		return nil, err
	}
	return readersOf(perms), nil
}

// labels reads the sensitivity labels of a file (POST .../extractSensitivityLabels). A format that cannot carry a
// label answers 400 or 415: it has none.
func (g *Graph) labels(ctx context.Context, id string) ([]string, error) {
	d, i, ok := splitRef(id)
	if !ok {
		return nil, ErrGone
	}
	resp, err := g.do(ctx, http.MethodPost, g.base()+"/drives/"+url.PathEscape(d)+"/items/"+url.PathEscape(i)+"/extractSensitivityLabels", "", []byte("{}"))
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	switch resp.StatusCode {
	case http.StatusOK:
	case http.StatusBadRequest, http.StatusUnsupportedMediaType, http.StatusUnprocessableEntity:
		return nil, nil
	default:
		return nil, statusErr(resp.StatusCode)
	}
	var out struct {
		Labels []struct {
			ID string `json:"sensitivityLabelId"`
		} `json:"labels"`
	}
	if json.NewDecoder(resp.Body).Decode(&out) != nil {
		return nil, ErrUnavailable
	}
	var ids []string
	for _, l := range out.Labels {
		ids = append(ids, strings.ToLower(l.ID))
	}
	return uniq(ids), nil
}

func (g *Graph) Content(ctx context.Context, it Item) (string, error) {
	d, i, ok := splitRef(it.ID)
	if !ok {
		return "", ErrGone
	}
	if it.Size > MaxDownload {
		return "", nil
	}
	resp, err := g.do(ctx, http.MethodGet, g.base()+"/drives/"+url.PathEscape(d)+"/items/"+url.PathEscape(i)+"/content", "", nil)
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
	x := drive.Extract(it.Name, data, drive.MaxIndexChars)
	if !x.Extracted {
		return "", nil
	}
	return x.Text, nil
}

func (g *Graph) Identity(ctx context.Context, email string) (Identity, error) {
	email = strings.ToLower(strings.TrimSpace(email))
	if email == "" || !strings.Contains(email, "@") {
		return Identity{}, ErrGone
	}
	var u struct {
		ID       string `json:"id"`
		Mail     string `json:"mail"`
		UPN      string `json:"userPrincipalName"`
		UserType string `json:"userType"`
	}
	if err := g.getJSON(ctx, g.base()+"/users/"+url.PathEscape(email)+"?$select=id,mail,userPrincipalName,userType", "", &u); err != nil {
		return Identity{}, err
	}
	keys := []string{UserKey(email), UserIDKey(u.ID), UserKey(u.Mail), UserKey(u.UPN), KeyAnyone}
	if !strings.EqualFold(u.UserType, "Guest") {
		keys = append(keys, KeyOrg) // a guest is not "a person of the organization"
	}
	err := g.pages(ctx, g.base()+"/users/"+url.PathEscape(u.ID)+"/transitiveMemberOf?$select=id,mail&$top=999", func(raw json.RawMessage) error {
		var v []struct {
			ID   string `json:"id"`
			Mail string `json:"mail"`
		}
		if json.Unmarshal(raw, &v) != nil {
			return ErrUnavailable
		}
		for _, m := range v {
			if m.ID != "" {
				keys = append(keys, GroupKey(m.ID))
			}
			if m.Mail != "" {
				keys = append(keys, GroupKey(m.Mail))
			}
		}
		return nil
	})
	if err != nil {
		return Identity{}, err
	}
	return Identity{Keys: uniq(lowerAll(keys))}, nil
}

// CanRead reads the permissions of the document now and compares them with the person's keys.
func (g *Graph) CanRead(ctx context.Context, id, _ string, who Identity) (bool, error) {
	r, err := g.Readers(ctx, id)
	if err != nil {
		if err == ErrGone {
			return false, ErrGone
		}
		return false, err
	}
	return Overlaps(r, who.Keys), nil
}
