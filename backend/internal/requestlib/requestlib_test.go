package requestlib

import (
	"errors"
	"reflect"
	"strings"
	"testing"

	"aiworkforce/backend/internal/domain"
)

func TestFields(t *testing.T) {
	got := Fields("Resume el contrato de {{cliente}} de {{ mes }} y de {{cliente}} {{}} {{x")
	if !reflect.DeepEqual(got, []string{"cliente", "mes"}) {
		t.Fatalf("fields = %v", got)
	}
}

func TestClean(t *testing.T) {
	if _, err := Clean(Input{Title: " ", Text: "x"}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatal("empty title")
	}
	if _, err := Clean(Input{Title: "t", Text: strings.Repeat("a", MaxText+1)}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatal("long text")
	}
	if in, err := Clean(Input{Title: " t ", Text: " {{a}} "}); err != nil || in.Title != "t" || in.Text != "{{a}}" {
		t.Fatalf("%v %v", in, err)
	}
}
