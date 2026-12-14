package m365

import (
	"archive/zip"
	"bytes"
	"encoding/json"
	"fmt"
	"html"
	"image"
	"image/color"
	"image/png"
	"net/url"
	"strings"

	"github.com/google/uuid"
)

// PackageConfig is what the manifests of an organization are made of.
type PackageConfig struct {
	OrgID   string
	OrgName string
	// AppURL is the public address of the app (HTTPS): the task panes live under /office-addin/*.
	AppURL string
	// BotAppID is the application (client) id of the bot registration of the platform.
	BotAppID string
	// AddinClientID is the application (client) id of the Entra registration of the add-ins (Office SSO).
	AddinClientID string
	Locale        string
}

func (c PackageConfig) host() string {
	u, err := url.Parse(c.AppURL)
	if err != nil {
		return ""
	}
	return u.Host
}

// AddinAudiences are the audiences the tokens of the add-ins carry.
func (c PackageConfig) AddinAudiences() []string {
	if c.AddinClientID == "" {
		return nil
	}
	return []string{c.AddinClientID, "api://" + c.host() + "/" + c.AddinClientID}
}

func shortName(c PackageConfig) string {
	if n := strings.TrimSpace(c.OrgName); n != "" && len([]rune(n)) <= 18 {
		return "mymlflow · " + n
	}
	return "mymlflow Office"
}

// TeamsManifest is the manifest of the Teams app of the organization (a personal, group-chat and team bot).
func TeamsManifest(c PackageConfig) ([]byte, error) {
	if c.BotAppID == "" || c.AppURL == "" {
		return nil, fmt.Errorf("%w: the bot application id and the public address are required", ErrInvalid)
	}
	cmds := map[string][2][2]string{
		"es": {{"pendientes", "Ver lo que espera tu aprobación"}, {"ayuda", "Qué puedo hacer por ti"}},
		"en": {{"pending", "See what awaits your approval"}, {"help", "What I can do for you"}},
		"pt": {{"pendentes", "Ver o que aguarda sua aprovação"}, {"ajuda", "O que posso fazer por você"}},
	}[firstNonEmpty(c.Locale, "es")]
	m := map[string]any{
		"$schema": "https://developer.microsoft.com/json-schemas/teams/v1.17/MicrosoftTeams.schema.json", "manifestVersion": "1.17", "version": "1.0.0",
		"id":        c.BotAppID,
		"developer": map[string]any{"name": "mymlflow Office", "websiteUrl": c.AppURL, "privacyUrl": c.AppURL + "/privacidad", "termsOfUseUrl": c.AppURL + "/terminos"},
		"name":      map[string]any{"short": shortName(c), "full": "mymlflow Office · agentes de tu empresa"},
		"description": map[string]any{"short": "Los agentes de tu empresa, en Teams.",
			"full": "Pide trabajo a los agentes de tu empresa desde Teams con tus permisos, y aprueba lo que espera tu decisión. Todo queda en la auditoría."},
		"icons":       map[string]any{"color": "color.png", "outline": "outline.png"},
		"accentColor": "#0A66C2",
		"bots": []any{map[string]any{"botId": c.BotAppID, "scopes": []string{"personal", "team", "groupChat"}, "supportsFiles": false, "isNotificationOnly": false,
			"commandLists": []any{map[string]any{"scopes": []string{"personal", "team", "groupChat"}, "commands": []any{
				map[string]any{"title": cmds[0][0], "description": cmds[0][1]}, map[string]any{"title": cmds[1][0], "description": cmds[1][1]}}}}}},
		"permissions":  []string{"identity", "messageTeamMembers"},
		"validDomains": []string{c.host()},
	}
	return json.MarshalIndent(m, "", "  ")
}

func iconColor() []byte {
	img := image.NewRGBA(image.Rect(0, 0, 192, 192))
	blue, white := color.RGBA{0x0A, 0x66, 0xC2, 0xFF}, color.RGBA{0xFF, 0xFF, 0xFF, 0xFF}
	for y := 0; y < 192; y++ {
		for x := 0; x < 192; x++ {
			img.Set(x, y, blue)
		}
	}
	for y := 56; y < 136; y++ { // a plain white "W"-like mark: two strokes, no text rendering dependency
		for x := 48; x < 144; x++ {
			d := (y - 56)
			if (x >= 48+d/2 && x < 60+d/2) || (x >= 132-d/2 && x < 144-d/2) || (y > 96 && (x >= 90 && x < 102)) {
				img.Set(x, y, white)
			}
		}
	}
	var b bytes.Buffer
	_ = png.Encode(&b, img)
	return b.Bytes()
}

func iconOutline() []byte {
	img := image.NewRGBA(image.Rect(0, 0, 32, 32))
	white := color.RGBA{0xFF, 0xFF, 0xFF, 0xFF}
	for i := 4; i < 28; i++ {
		img.Set(i, 4, white)
		img.Set(i, 27, white)
		img.Set(4, i, white)
		img.Set(27, i, white)
	}
	var b bytes.Buffer
	_ = png.Encode(&b, img)
	return b.Bytes()
}

func zipFiles(files map[string][]byte, order []string) ([]byte, error) {
	var b bytes.Buffer
	zw := zip.NewWriter(&b)
	for _, n := range order {
		w, err := zw.Create(n)
		if err != nil {
			return nil, err
		}
		if _, err := w.Write(files[n]); err != nil {
			return nil, err
		}
	}
	if err := zw.Close(); err != nil {
		return nil, err
	}
	return b.Bytes(), nil
}

// TeamsPackage is the .zip the administrator uploads to Teams (manifest + the two icons).
func TeamsPackage(c PackageConfig) ([]byte, error) {
	m, err := TeamsManifest(c)
	if err != nil {
		return nil, err
	}
	return zipFiles(map[string][]byte{"manifest.json": m, "color.png": iconColor(), "outline.png": iconOutline()}, []string{"manifest.json", "color.png", "outline.png"})
}

// Hosts of the add-ins, with the names Office uses for them.
var AddinHosts = []struct{ Key, Office, Title string }{
	{"word", "Document", "Word"}, {"excel", "Workbook", "Excel"}, {"powerpoint", "Presentation", "PowerPoint"}, {"outlook", "Mailbox", "Outlook"},
}

// AddinManifest is the manifest (XML) of the add-in for one host. The org id in the address is only a hint for the task pane: the
// organization of a call is always the one bound to the tenant that signed it.
func AddinManifest(c PackageConfig, hostKey string) ([]byte, error) {
	if c.AppURL == "" || c.AddinClientID == "" {
		return nil, fmt.Errorf("%w: the public address and the add-in application id are required", ErrInvalid)
	}
	var h struct{ Key, Office, Title string }
	for _, x := range AddinHosts {
		if x.Key == hostKey {
			h = x
		}
	}
	if h.Key == "" {
		return nil, fmt.Errorf("%w: unknown host", ErrInvalid)
	}
	base := strings.TrimRight(c.AppURL, "/") + "/office-addin/" + h.Key
	src := base + "?org=" + url.QueryEscape(c.OrgID)
	id := uuid.NewSHA1(uuid.NameSpaceURL, []byte("workforce-addin:"+c.AddinClientID+":"+h.Key)).String()
	e := html.EscapeString
	name := shortName(c) + " " + h.Title
	var host string
	if h.Key == "outlook" {
		host = fmt.Sprintf(`
          <Host xsi:type="MailHost">
            <DesktopFormFactor>
              <ExtensionPoint xsi:type="MessageReadCommandSurface">
                <OfficeTab id="TabDefault"><Group id="wfGroupRead"><Label resid="Group.Label"/>
                  <Control xsi:type="Button" id="wfOpenRead"><Label resid="Task.Label"/><Supertip><Title resid="Task.Label"/><Description resid="Task.Tip"/></Supertip>
                    <Icon><bt:Image size="16" resid="Icon.16"/><bt:Image size="32" resid="Icon.32"/><bt:Image size="80" resid="Icon.80"/></Icon>
                    <Action xsi:type="ShowTaskpane"><SourceLocation resid="Taskpane.Url"/></Action></Control></Group></OfficeTab>
              </ExtensionPoint>
              <ExtensionPoint xsi:type="MessageComposeCommandSurface">
                <OfficeTab id="TabDefault"><Group id="wfGroupCompose"><Label resid="Group.Label"/>
                  <Control xsi:type="Button" id="wfOpenCompose"><Label resid="Task.Label"/><Supertip><Title resid="Task.Label"/><Description resid="Task.Tip"/></Supertip>
                    <Icon><bt:Image size="16" resid="Icon.16"/><bt:Image size="32" resid="Icon.32"/><bt:Image size="80" resid="Icon.80"/></Icon>
                    <Action xsi:type="ShowTaskpane"><SourceLocation resid="Taskpane.Url"/></Action></Control></Group></OfficeTab>
              </ExtensionPoint>
            </DesktopFormFactor>
          </Host>`)
	} else {
		host = fmt.Sprintf(`
          <Host xsi:type="%s">
            <DesktopFormFactor>
              <GetStarted><Title resid="Task.Label"/><Description resid="Task.Tip"/><LearnMoreUrl resid="Taskpane.Url"/></GetStarted>
              <FunctionFile resid="Taskpane.Url"/>
              <ExtensionPoint xsi:type="PrimaryCommandSurface">
                <OfficeTab id="TabHome"><Group id="wfGroup"><Label resid="Group.Label"/>
                  <Control xsi:type="Button" id="wfOpen"><Label resid="Task.Label"/><Supertip><Title resid="Task.Label"/><Description resid="Task.Tip"/></Supertip>
                    <Icon><bt:Image size="16" resid="Icon.16"/><bt:Image size="32" resid="Icon.32"/><bt:Image size="80" resid="Icon.80"/></Icon>
                    <Action xsi:type="ShowTaskpane"><TaskpaneId>wfPane</TaskpaneId><SourceLocation resid="Taskpane.Url"/></Action></Control></Group></OfficeTab>
              </ExtensionPoint>
            </DesktopFormFactor>
          </Host>`, h.Office)
	}
	perm, req := "ReadWriteDocument", ""
	if h.Key == "outlook" {
		perm = "ReadWriteItem"
		req = `<Requirements><Sets><Set Name="Mailbox" MinVersion="1.8"/></Sets></Requirements>`
	}
	xml := fmt.Sprintf(`<?xml version="1.0" encoding="UTF-8"?>
<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
  xmlns:bt="http://schemas.microsoft.com/office/officeappbasictypes/1.0" xmlns:ov="http://schemas.microsoft.com/office/taskpaneappversionoverrides"
  xsi:type="%s">
  <Id>%s</Id>
  <Version>1.0.0.0</Version>
  <ProviderName>mymlflow Office</ProviderName>
  <DefaultLocale>es-ES</DefaultLocale>
  <DisplayName DefaultValue="%s"/>
  <Description DefaultValue="Los agentes de tu empresa dentro de %s, con tus permisos. Nada se envía solo."/>
  <IconUrl DefaultValue="%s/icon-64.png"/>
  <HighResolutionIconUrl DefaultValue="%s/icon-128.png"/>
  <SupportUrl DefaultValue="%s"/>
  <AppDomains><AppDomain>%s</AppDomain></AppDomains>
  <Hosts><Host Name="%s"/></Hosts>
  %s
  <DefaultSettings><SourceLocation DefaultValue="%s"/></DefaultSettings>
  <Permissions>%s</Permissions>
  <VersionOverrides xmlns="http://schemas.microsoft.com/office/taskpaneappversionoverrides" xsi:type="VersionOverridesV1_0">
    %s
    <Hosts>%s
    </Hosts>
    <Resources>
      <bt:Images>
        <bt:Image id="Icon.16" DefaultValue="%s/icon-16.png"/><bt:Image id="Icon.32" DefaultValue="%s/icon-32.png"/><bt:Image id="Icon.80" DefaultValue="%s/icon-80.png"/>
      </bt:Images>
      <bt:Urls><bt:Url id="Taskpane.Url" DefaultValue="%s"/></bt:Urls>
      <bt:ShortStrings><bt:String id="Group.Label" DefaultValue="mymlflow Office"/><bt:String id="Task.Label" DefaultValue="Abrir mymlflow Office"/></bt:ShortStrings>
      <bt:LongStrings><bt:String id="Task.Tip" DefaultValue="Pide trabajo a los agentes de tu empresa desde aquí."/></bt:LongStrings>
    </Resources>
    <WebApplicationInfo><Id>%s</Id><Resource>api://%s/%s</Resource><Scopes><Scope>openid</Scope><Scope>profile</Scope></Scopes></WebApplicationInfo>
  </VersionOverrides>
</OfficeApp>
`, map[bool]string{true: "MailApp", false: "TaskPaneApp"}[h.Key == "outlook"], id, e(name), e(h.Title), e(c.AppURL+"/office-addin"), e(c.AppURL+"/office-addin"),
		e(c.AppURL), e(c.host()), h.Office, req, e(src), perm, "", host, e(c.AppURL+"/office-addin"), e(c.AppURL+"/office-addin"), e(c.AppURL+"/office-addin"), e(src),
		e(c.AddinClientID), e(c.host()), e(c.AddinClientID))
	if h.Key == "outlook" {
		// A mail add-in is a MailApp: it has form settings and activation rules instead of default settings.
		xml = strings.Replace(xml, `<DefaultSettings><SourceLocation DefaultValue="`+e(src)+`"/></DefaultSettings>`,
			`<FormSettings><Form xsi:type="ItemRead"><DesktopSettings><SourceLocation DefaultValue="`+e(src)+`"/><RequestedHeight>250</RequestedHeight></DesktopSettings></Form></FormSettings>`, 1)
		xml = strings.Replace(xml, `<Permissions>ReadWriteItem</Permissions>`, `<Permissions>ReadWriteItem</Permissions><Rule xsi:type="RuleCollection" Mode="Or"><Rule xsi:type="ItemIs" ItemType="Message" FormType="Read"/><Rule xsi:type="ItemIs" ItemType="Message" FormType="Edit"/></Rule>`, 1)
	}
	return []byte(xml), nil
}

// AddinPackage is a .zip with the four manifests of the organization.
func AddinPackage(c PackageConfig) ([]byte, error) {
	files := map[string][]byte{}
	var order []string
	for _, h := range AddinHosts {
		m, err := AddinManifest(c, h.Key)
		if err != nil {
			return nil, err
		}
		n := "workforce-" + h.Key + ".xml"
		files[n] = m
		order = append(order, n)
	}
	return zipFiles(files, order)
}
