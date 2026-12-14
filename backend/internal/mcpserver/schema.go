package mcpserver

// Small helpers to write the JSON Schemas of the catalog. Every schema closes additionalProperties: an argument the
// catalog does not declare never reaches a handler.

type m = map[string]any

func obj(required []string, props m) m {
	if props == nil {
		props = m{}
	}
	s := m{"type": "object", "properties": props, "additionalProperties": false}
	if len(required) > 0 {
		s["required"] = required
	}
	return s
}

func str(desc string) m { return m{"type": "string", "description": desc, "maxLength": 4000} }

// ident is an identifier that goes into a path: no slash, no query, no backslash.
func ident(desc string) m {
	return m{"type": "string", "description": desc, "minLength": 1, "maxLength": 200, "pattern": `^[^/?#\\]+$`}
}
func long(desc string) m { return m{"type": "string", "description": desc, "maxLength": 200000} }
func num(desc string, min, max int) m {
	return m{"type": "integer", "description": desc, "minimum": min, "maximum": max}
}
func enum(desc string, vals ...string) m {
	return m{"type": "string", "description": desc, "enum": vals}
}
func answers() m {
	return m{"type": "object", "description": "Respuestas del formulario: nombre del campo y su valor, en texto.",
		"additionalProperties": m{"type": "string", "maxLength": 4000}, "maxProperties": 60}
}
func strs(desc string) m {
	return m{"type": "array", "description": desc, "items": m{"type": "string", "maxLength": 200}, "maxItems": 20}
}
