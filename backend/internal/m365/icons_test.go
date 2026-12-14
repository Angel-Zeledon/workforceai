package m365

import (
	"bytes"
	"image/png"
	"testing"
)

// TestTeamsIconsAreMymlflowAtTheSizesTeamsAsks: color 192x192 (opaque tile, never the old flat blue square) and outline 32x32 (white on transparent).
func TestTeamsIconsAreMymlflowAtTheSizesTeamsAsks(t *testing.T) {
	color, err := png.Decode(bytes.NewReader(iconColor()))
	if err != nil {
		t.Fatalf("color.png is not a PNG: %v", err)
	}
	if b := color.Bounds(); b.Dx() != 192 || b.Dy() != 192 {
		t.Errorf("color icon must be 192x192, got %dx%d", b.Dx(), b.Dy())
	}
	// The mymlflow tile is navy (#0f1e45) with white and cyan letters; the old icon was a flat #0A66C2 square.
	r, g, b, _ := color.At(96, 4).RGBA()
	if r>>8 != 0x0f || g>>8 != 0x1e || b>>8 != 0x45 {
		t.Errorf("color icon background is not the mymlflow navy: %x %x %x", r>>8, g>>8, b>>8)
	}
	outline, err := png.Decode(bytes.NewReader(iconOutline()))
	if err != nil {
		t.Fatalf("outline.png is not a PNG: %v", err)
	}
	if bd := outline.Bounds(); bd.Dx() != 32 || bd.Dy() != 32 {
		t.Errorf("outline icon must be 32x32, got %dx%d", bd.Dx(), bd.Dy())
	}
	white, transparent := 0, 0
	for y := 0; y < 32; y++ {
		for x := 0; x < 32; x++ {
			r, g, b, a := outline.At(x, y).RGBA()
			switch {
			case a == 0:
				transparent++
			case r == a && g == a && b == a: // white (premultiplied)
				white++
			default:
				if a > 0 && (r != a || g != a || b != a) {
					t.Fatalf("outline must be white only, pixel %d,%d is not", x, y)
				}
			}
		}
	}
	if white < 30 || transparent < 300 {
		t.Errorf("outline must be a white shape on a transparent background (white=%d transparent=%d)", white, transparent)
	}
}
