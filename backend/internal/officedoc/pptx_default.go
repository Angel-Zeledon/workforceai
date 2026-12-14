package officedoc

import "strings"

// The default master used when a department has not uploaded its own template:
// blue #0A66C2 on white, 16:9, five layouts (title, title and content, section,
// title only, blank). A company template always wins over this one.

const (
	nsA = `xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"`
	nsR = `xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"`
	nsP = `xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"`
	hdr = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>`

	grpXML = `<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>` +
		`<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>`

	defaultSldCX, defaultSldCY = 12192000, 6858000
)

func phShape(id int, name, ph string, x, y, cx, cy int, body string) string {
	xf := ""
	if cx > 0 {
		xf = `<a:xfrm><a:off x="` + itoa(x) + `" y="` + itoa(y) + `"/><a:ext cx="` + itoa(cx) + `" cy="` + itoa(cy) + `"/></a:xfrm>`
	}
	return `<p:sp><p:nvSpPr><p:cNvPr id="` + itoa(id) + `" name="` + name + `"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph ` + ph + `/></p:nvPr></p:nvSpPr>` +
		`<p:spPr>` + xf + `</p:spPr><p:txBody><a:bodyPr/><a:lstStyle/>` + body + `</p:txBody></p:sp>`
}

func layoutXML(typ, name string, shapes string) string {
	t := ""
	if typ != "" {
		t = ` type="` + typ + `"`
	}
	return hdr + `<p:sldLayout ` + nsA + ` ` + nsR + ` ` + nsP + t + ` preserve="1"><p:cSld name="` + name + `"><p:spTree>` + grpXML + shapes +
		`</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>`
}

func lvl(n int, marL, indent int, sz int) string {
	return `<a:lvl` + itoa(n) + `pPr marL="` + itoa(marL) + `" indent="` + itoa(indent) + `"><a:buFont typeface="Arial"/><a:buChar char="&#8226;"/>` +
		`<a:defRPr sz="` + itoa(sz) + `"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/></a:defRPr></a:lvl` + itoa(n) + `pPr>`
}

func defaultMaster() string {
	title := phShape(2, "Title Placeholder 1", `type="title"`, 609600, 365125, 10972800, 1143000, `<a:p><a:r><a:rPr lang="es-ES"/><a:t>Titulo</a:t></a:r></a:p>`)
	body := phShape(3, "Text Placeholder 2", `type="body" idx="1"`, 609600, 1690688, 10972800, 4486275, `<a:p><a:pPr lvl="0"/><a:r><a:rPr lang="es-ES"/><a:t>Texto</a:t></a:r></a:p>`)
	bar := `<p:sp><p:nvSpPr><p:cNvPr id="4" name="Barra"/><p:cNvSpPr/><p:nvPr userDrawn="1"/></p:nvSpPr><p:spPr><a:xfrm><a:off x="0" y="6700000"/><a:ext cx="12192000" cy="158000"/></a:xfrm>` +
		`<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:solidFill><a:schemeClr val="accent1"/></a:solidFill><a:ln><a:noFill/></a:ln></p:spPr></p:sp>`
	return hdr + `<p:sldMaster ` + nsA + ` ` + nsR + ` ` + nsP + `><p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg><p:spTree>` + grpXML + title + body + bar + `</p:spTree></p:cSld>` +
		`<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>` +
		`<p:sldLayoutIdLst>` +
		`<p:sldLayoutId id="2147483649" r:id="rId1"/><p:sldLayoutId id="2147483650" r:id="rId2"/><p:sldLayoutId id="2147483651" r:id="rId3"/>` +
		`<p:sldLayoutId id="2147483652" r:id="rId4"/><p:sldLayoutId id="2147483653" r:id="rId5"/></p:sldLayoutIdLst>` +
		`<p:txStyles><p:titleStyle><a:lvl1pPr algn="l"><a:defRPr sz="3200" b="1"><a:solidFill><a:schemeClr val="accent1"/></a:solidFill><a:latin typeface="+mj-lt"/></a:defRPr></a:lvl1pPr></p:titleStyle>` +
		`<p:bodyStyle>` + lvl(1, 285750, -285750, 2000) + lvl(2, 685800, -285750, 1800) + lvl(3, 1085850, -285750, 1600) + `</p:bodyStyle>` +
		`<p:otherStyle><a:defPPr><a:defRPr lang="es-ES"/></a:defPPr></p:otherStyle></p:txStyles></p:sldMaster>`
}

func defaultLayouts() []string {
	ttl := func(id int, ph string, x, y, cx, cy int) string {
		return phShape(id, "Title "+itoa(id), ph, x, y, cx, cy, `<a:p><a:r><a:rPr lang="es-ES"/><a:t>Titulo</a:t></a:r></a:p>`)
	}
	bdy := func(id int, ph string, x, y, cx, cy int) string {
		return phShape(id, "Content "+itoa(id), ph, x, y, cx, cy, `<a:p><a:pPr lvl="0"/><a:r><a:rPr lang="es-ES"/><a:t>Texto</a:t></a:r></a:p>`)
	}
	return []string{
		layoutXML("title", "Portada", ttl(2, `type="ctrTitle"`, 914400, 2130425, 10363200, 1470025)+
			phShape(3, "Subtitle 2", `type="subTitle" idx="1"`, 914400, 3702050, 10363200, 1752600, `<a:p><a:r><a:rPr lang="es-ES"/><a:t>Subtitulo</a:t></a:r></a:p>`)),
		layoutXML("obj", "Titulo y contenido", ttl(2, `type="title"`, 609600, 365125, 10972800, 1143000)+bdy(3, `idx="1"`, 609600, 1690688, 10972800, 4486275)),
		layoutXML("secHead", "Seccion", ttl(2, `type="title"`, 914400, 2743200, 10363200, 1470025)),
		layoutXML("titleOnly", "Solo titulo", ttl(2, `type="title"`, 609600, 365125, 10972800, 1143000)),
		layoutXML("blank", "En blanco", ""),
	}
}

const defaultTheme = hdr + `<a:theme ` + nsA + ` name="Oficina"><a:themeElements>` +
	`<a:clrScheme name="Oficina"><a:dk1><a:srgbClr val="1A1A1A"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="1F2A37"/></a:dk2><a:lt2><a:srgbClr val="F3F6FA"/></a:lt2>` +
	`<a:accent1><a:srgbClr val="0A66C2"/></a:accent1><a:accent2><a:srgbClr val="378FE9"/></a:accent2><a:accent3><a:srgbClr val="5E6D7E"/></a:accent3><a:accent4><a:srgbClr val="2F9E6F"/></a:accent4>` +
	`<a:accent5><a:srgbClr val="D98E04"/></a:accent5><a:accent6><a:srgbClr val="C0392B"/></a:accent6><a:hlink><a:srgbClr val="0A66C2"/></a:hlink><a:folHlink><a:srgbClr val="5E6D7E"/></a:folHlink></a:clrScheme>` +
	`<a:fontScheme name="Oficina"><a:majorFont><a:latin typeface="IBM Plex Sans"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont><a:minorFont><a:latin typeface="IBM Plex Sans"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont></a:fontScheme>` +
	`<a:fmtScheme name="Oficina"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>` +
	`<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="28575"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>` +
	`<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>` +
	`<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>` +
	`</a:themeElements></a:theme>`

// defaultPkg builds the empty presentation (master, layouts, theme, no slides).
func defaultPkg(title string) *pkg {
	p := newPkg()
	var ct strings.Builder
	ct.WriteString(hdr + `<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">` +
		`<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>` +
		`<Override PartName="/ppt/presentation.xml" ContentType="` + ctPres + `"/>` +
		`<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>` +
		`<Override PartName="/ppt/theme/theme1.xml" ContentType="` + ctTheme + `"/>` +
		`<Override PartName="/ppt/tableStyles.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml"/>` +
		`<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>`)
	layouts := defaultLayouts()
	for i := range layouts {
		ct.WriteString(`<Override PartName="/ppt/slideLayouts/slideLayout` + itoa(i+1) + `.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>`)
	}
	ct.WriteString(`</Types>`)
	p.set("[Content_Types].xml", []byte(ct.String()))
	p.set("_rels/.rels", []byte(hdr+`<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">`+
		`<Relationship Id="rId1" Type="`+relNS+`officeDocument" Target="ppt/presentation.xml"/>`+
		`<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>`))
	p.set("docProps/core.xml", []byte(hdr+`<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" `+
		`xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>`+esc(title)+`</dc:title><dc:creator>mymlflow Office</dc:creator></cp:coreProperties>`))
	p.set("ppt/presentation.xml", []byte(hdr+`<p:presentation `+nsA+` `+nsR+` `+nsP+`><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>`+
		`<p:sldSz cx="`+itoa(defaultSldCX)+`" cy="`+itoa(defaultSldCY)+`"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>`))
	p.set("ppt/_rels/presentation.xml.rels", []byte(hdr+`<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">`+
		`<Relationship Id="rId1" Type="`+relNS+`slideMaster" Target="slideMasters/slideMaster1.xml"/>`+
		`<Relationship Id="rId2" Type="`+relNS+`theme" Target="theme/theme1.xml"/>`+
		`<Relationship Id="rId3" Type="`+relNS+`tableStyles" Target="tableStyles.xml"/></Relationships>`))
	p.set("ppt/tableStyles.xml", []byte(hdr+`<a:tblStyleLst `+nsA+` def="{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"/>`))
	p.set("ppt/theme/theme1.xml", []byte(defaultTheme))
	p.set("ppt/slideMasters/slideMaster1.xml", []byte(defaultMaster()))
	var mrels strings.Builder
	mrels.WriteString(hdr + `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">`)
	for i, l := range layouts {
		n := itoa(i + 1)
		p.set("ppt/slideLayouts/slideLayout"+n+".xml", []byte(l))
		p.set("ppt/slideLayouts/_rels/slideLayout"+n+".xml.rels", []byte(hdr+`<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">`+
			`<Relationship Id="rId1" Type="`+relNS+`slideMaster" Target="../slideMasters/slideMaster1.xml"/></Relationships>`))
		mrels.WriteString(`<Relationship Id="rId` + n + `" Type="` + relNS + `slideLayout" Target="../slideLayouts/slideLayout` + n + `.xml"/>`)
	}
	mrels.WriteString(`<Relationship Id="rId6" Type="` + relNS + `theme" Target="../theme/theme1.xml"/></Relationships>`)
	p.set("ppt/slideMasters/_rels/slideMaster1.xml.rels", []byte(mrels.String()))
	return p
}
