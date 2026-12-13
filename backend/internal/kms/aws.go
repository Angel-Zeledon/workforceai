package kms

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"sort"
	"strings"
	"time"
)

// AWSCreds are the platform's credentials for AWS (a role of the platform that the customer's key policy / grant names).
type AWSCreds struct {
	AccessKeyID, SecretAccessKey, SessionToken string
}

// AWS is AWS KMS over its JSON API, signed with Signature Version 4. The key reference is the customer's key ARN (or alias ARN):
// the region and the partition come from it, so a company in another region needs no deployment setting.
type AWS struct {
	Creds func(ctx context.Context) (AWSCreds, error)
	// Endpoint overrides https://kms.<region>.<domain> (tests).
	Endpoint string
	HTTP     *http.Client
	Now      func() time.Time
}

var awsARN = regexp.MustCompile(`^arn:(aws|aws-cn|aws-us-gov):kms:([a-z]{2}(?:-[a-z]+)+-[0-9]):([0-9]{12}):(key|alias)/[A-Za-z0-9:/_-]{1,256}$`)

func (a *AWS) endpoint(keyRef string) (string, string, error) {
	m := awsARN.FindStringSubmatch(keyRef)
	if m == nil {
		return "", "", ErrBadKeyRef
	}
	if a.Endpoint != "" {
		return a.Endpoint, m[2], nil
	}
	dom := "amazonaws.com"
	if m[1] == "aws-cn" {
		dom = "amazonaws.com.cn"
	}
	return "https://kms." + m[2] + "." + dom, m[2], nil
}

// awsContext binds every ciphertext to this application (an attacker cannot make another application's data key open here).
var awsContext = map[string]string{"app": "aiworkforce"}

func (a *AWS) call(ctx context.Context, keyRef, target string, in map[string]any) (map[string]any, error) {
	ep, region, err := a.endpoint(keyRef)
	if err != nil {
		return nil, err
	}
	creds, err := a.Creds(ctx)
	if err != nil || creds.AccessKeyID == "" {
		return nil, fmt.Errorf("%w: the platform has no AWS credentials", ErrUnavailable)
	}
	req, raw, err := jsonReq(ctx, http.MethodPost, ep+"/", in)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/x-amz-json-1.1")
	req.Header.Set("X-Amz-Target", "TrentService."+target)
	now := time.Now
	if a.Now != nil {
		now = a.Now
	}
	signV4(req, raw, creds, region, "kms", now())
	status, body, err := newHTTP(a.HTTP).do(req)
	if err != nil {
		return nil, err
	}
	if status == http.StatusOK {
		var out map[string]any
		if err := json.Unmarshal(body, &out); err != nil {
			return nil, unavailable("aws: unreadable answer", status)
		}
		return out, nil
	}
	var e struct {
		Type string `json:"__type"`
	}
	_ = json.Unmarshal(body, &e)
	t := e.Type
	if i := strings.LastIndex(t, "#"); i >= 0 {
		t = t[i+1:]
	}
	switch t {
	case "DisabledException", "KMSInvalidStateException", "NotFoundException", "AccessDeniedException", "IncorrectKeyException",
		"InvalidKeyUsageException", "InvalidGrantTokenException", "KeyUnavailableException":
		if t == "KeyUnavailableException" { // the service itself could not use the key: transient
			return nil, unavailable("aws: "+t, status)
		}
		return nil, revoked("aws: " + t)
	}
	return nil, unavailable("aws: "+t, status) // throttling, our credentials (UnrecognizedClient, ExpiredToken), 5xx...
}

func (a *AWS) Encrypt(ctx context.Context, keyRef string, plain []byte) ([]byte, error) {
	out, err := a.call(ctx, keyRef, "Encrypt", map[string]any{"KeyId": keyRef, "Plaintext": base64.StdEncoding.EncodeToString(plain), "EncryptionContext": awsContext})
	if err != nil {
		return nil, err
	}
	s, _ := out["CiphertextBlob"].(string)
	b, err := base64.StdEncoding.DecodeString(s)
	if err != nil || len(b) == 0 {
		return nil, unavailable("aws: no ciphertext", 200)
	}
	return b, nil
}

func (a *AWS) Decrypt(ctx context.Context, keyRef string, ct []byte) ([]byte, error) {
	out, err := a.call(ctx, keyRef, "Decrypt", map[string]any{"KeyId": keyRef, "CiphertextBlob": base64.StdEncoding.EncodeToString(ct), "EncryptionContext": awsContext})
	if err != nil {
		return nil, err
	}
	s, _ := out["Plaintext"].(string)
	b, err := base64.StdEncoding.DecodeString(s)
	if err != nil || len(b) == 0 {
		return nil, unavailable("aws: no plaintext", 200)
	}
	return b, nil
}

// ---- Signature Version 4 ----

func hmacSHA256(key []byte, data string) []byte {
	m := hmac.New(sha256.New, key)
	m.Write([]byte(data))
	return m.Sum(nil)
}

// signV4 signs r (headers host, x-amz-*, content-type when set) and sets X-Amz-Date, X-Amz-Security-Token and Authorization.
func signV4(r *http.Request, body []byte, c AWSCreds, region, service string, now time.Time) {
	now = now.UTC()
	amzDate := now.Format("20060102T150405Z")
	day := now.Format("20060102")
	r.Header.Set("X-Amz-Date", amzDate)
	if c.SessionToken != "" {
		r.Header.Set("X-Amz-Security-Token", c.SessionToken)
	}
	host := r.URL.Host
	hdr := map[string]string{"host": host}
	for k, v := range r.Header {
		lk := strings.ToLower(k)
		if strings.HasPrefix(lk, "x-amz-") || lk == "content-type" {
			hdr[lk] = strings.Join(strings.Fields(strings.Join(v, ",")), " ")
		}
	}
	names := make([]string, 0, len(hdr))
	for k := range hdr {
		names = append(names, k)
	}
	sort.Strings(names)
	var canonHdr strings.Builder
	for _, k := range names {
		canonHdr.WriteString(k + ":" + hdr[k] + "\n")
	}
	signed := strings.Join(names, ";")
	path := r.URL.EscapedPath()
	if path == "" {
		path = "/"
	}
	ph := sha256.Sum256(body)
	canon := strings.Join([]string{r.Method, path, r.URL.RawQuery, canonHdr.String(), signed, hex.EncodeToString(ph[:])}, "\n")
	ch := sha256.Sum256([]byte(canon))
	scope := day + "/" + region + "/" + service + "/aws4_request"
	sts := "AWS4-HMAC-SHA256\n" + amzDate + "\n" + scope + "\n" + hex.EncodeToString(ch[:])
	k := hmacSHA256([]byte("AWS4"+c.SecretAccessKey), day)
	k = hmacSHA256(k, region)
	k = hmacSHA256(k, service)
	k = hmacSHA256(k, "aws4_request")
	sig := hex.EncodeToString(hmacSHA256(k, sts))
	r.Header.Set("Authorization", "AWS4-HMAC-SHA256 Credential="+c.AccessKeyID+"/"+scope+", SignedHeaders="+signed+", Signature="+sig)
}
