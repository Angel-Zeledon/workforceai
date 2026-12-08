// Command gen regenerates internal/academy/units.json and internal/academy/formacion.json (the version and the minutes
// of the employee training module) from the content of the frontend (frontend/src/content/capacitacion/*.json).
// Run it from backend/:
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
	trainDst := "internal/academy/formacion.json"
	if len(os.Args) > 3 {
		trainDst = os.Args[3]
	}
	tr, err := academy.TrainingFromContent(src)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	if err := os.WriteFile(trainDst, academy.MarshalTraining(tr), 0o644); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	fmt.Printf("formación %s versión %d (%d min) en %s\n", tr.Module, tr.Version, tr.Minutes, trainDst)
}
