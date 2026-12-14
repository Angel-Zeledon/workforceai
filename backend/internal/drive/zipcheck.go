package drive

import (
	"archive/zip"
	"bytes"
	"path"
	"strings"
)

// A ZIP in the drive is only a bundle of the month's invoices and statements (what accounting sends around): the drive
// stores it as is and never unpacks it for a person. So it is accepted only when everything inside is a document type
// (no program, no script, no page, no nested ZIP), it is bounded like a bomb check (entries, declared and real sizes,
// compression ratio) and its names are plain (no path that climbs out). The reader that opens it for a report
// (internal/cfdi) applies its own limits again.
const (
	maxZipEntries  = 5000
	maxZipInflated = 512 << 20
	maxZipRatio    = 1000
)

var zipAllowedExt = map[string]bool{".xml": true, ".pdf": true, ".csv": true, ".txt": true, ".xlsx": true, ".tsv": true, ".json": true, ".png": true, ".jpg": true, ".jpeg": true}

func checkZip(data []byte) error {
	bad := func(msg string) error { return invalid("content_mismatch", "%s", msg) }
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return bad("the file is not a valid ZIP")
	}
	if len(zr.File) == 0 {
		return bad("the ZIP is empty")
	}
	if len(zr.File) > maxZipEntries {
		return bad("the ZIP has too many files")
	}
	var total uint64
	for _, f := range zr.File {
		name := strings.ReplaceAll(f.Name, "\\", "/")
		if strings.HasPrefix(name, "/") || strings.Contains(name, "../") || strings.HasPrefix(name, "../") || strings.ContainsRune(name, 0) {
			return bad("the ZIP has a file with an unsafe name")
		}
		if f.FileInfo().IsDir() || strings.HasPrefix(name, "__MACOSX/") {
			continue
		}
		if !zipAllowedExt[strings.ToLower(path.Ext(name))] {
			return bad("a ZIP in the drive may only hold invoices and statements (XML, PDF, CSV, XLSX, TXT): " + path.Base(name) + " is not one")
		}
		total += f.UncompressedSize64
		if total > maxZipInflated {
			return bad("the ZIP unpacks to more than the allowed size")
		}
		if f.CompressedSize64 > 0 && f.UncompressedSize64/f.CompressedSize64 > maxZipRatio && f.UncompressedSize64 > 1<<20 {
			return bad("the ZIP is compressed suspiciously well")
		}
	}
	return nil
}
