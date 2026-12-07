// Command gen regenerates internal/academy/units.json from the practice content of the frontend
// (frontend/src/content/capacitacion/*.json). Run it from backend/:
//
//	go run ./internal/academy/gen
package main

import (
	"fmt"
	"os"

	"aiworkforce/backend/internal/academy"
)

func main() {
	src, dst := "../frontend/src/content/capacitacion", "internal/academy/units.json"
	if len(os.Args) > 1 {
		src = os.Args[1]
	}
	if len(os.Args) > 2 {
		dst = os.Args[2]
	}
	units, err := academy.UnitsFromContent(src)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	if err := os.WriteFile(dst, academy.MarshalUnits(units), 0o644); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	fmt.Printf("%d unidades en %s\n", len(units), dst)
}
