package connections

import "testing"

// A source that goes through a company connector names an INTERNAL address: plain http and private hosts are normal
// there (the connector's own allow-list decides). Without a connector the rules are exactly what they were.
func TestNormalizeMCPThroughAConnector(t *testing.T) {
	internal := "http://erp.interno:8080/mcp"
	if _, err := (Source{BaseURL: internal}).NormalizeMCP(); err == nil {
		t.Fatal("a plain-http internal address without a connector must still be refused")
	}
	n, err := (Source{BaseURL: internal, ConnectorID: " cn_abc123 "}).NormalizeMCP()
	if err != nil || n.ConnectorID != "cn_abc123" || n.BaseURL != internal {
		t.Fatalf("through a connector: %+v %v", n, err)
	}
	for _, bad := range []Source{
		{BaseURL: internal, ConnectorID: "has space"},
		{BaseURL: internal, ConnectorID: "../x"},
		{BaseURL: "ftp://erp.interno/mcp", ConnectorID: "cn_a"},
		{BaseURL: "http://user:pw@erp.interno/mcp", ConnectorID: "cn_a"},
		{BaseURL: "http://erp.interno/mcp?token=1", ConnectorID: "cn_a"},
		{BaseURL: "", ConnectorID: "cn_a"},
	} {
		if _, err := bad.NormalizeMCP(); err == nil {
			t.Errorf("%+v must be refused", bad)
		}
	}
	// a generic HTTP source can never carry a connector
	if _, err := normSource(SourceProvider, &Source{BaseURL: "https://api.example.test", Auth: SourceAuth{Style: "bearer"}, ConnectorID: "cn_a"}); err == nil {
		t.Fatal("custom_api does not go through connectors")
	}
}

func TestChangingTheConnectorChangesTheCredentialTarget(t *testing.T) {
	a := Connection{Source: &Source{BaseURL: "http://erp.interno/mcp", ConnectorID: "cn_a"}}
	b := Connection{Source: &Source{BaseURL: "http://erp.interno/mcp", ConnectorID: "cn_b"}}
	d := Connection{Source: &Source{BaseURL: "http://erp.interno/mcp"}}
	if credentialTarget(a) == credentialTarget(b) || credentialTarget(a) == credentialTarget(d) {
		t.Fatal("moving a key to another connector must count as changing where it goes")
	}
}
