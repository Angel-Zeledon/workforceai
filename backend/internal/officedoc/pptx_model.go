package officedoc

import (
	"encoding/base64"
	"encoding/json"
	"fmt"
	"strings"
	"unicode/utf8"
)

// FormatPPTX is the PowerPoint format (a deck: Deck / Slide, not Doc).
const FormatPPTX = "pptx"

// Limits of a deck.
const (
	MaxSlides        = 100
	MaxSlideBullets  = 30
	MaxSlideTableRow = 40
	MaxSlideTableCol = 12
	MaxChartCats     = 60
	MaxChartSeries   = 8
	MaxSlideImage    = 8 << 20
	MaxNotesRunes    = 5000
	MaxDeckRunes     = 200000
)

// Slide is one slide. Layout names a layout of the template ("title", "content", "section", "title_only",
// "blank" or the exact name of a layout of the company template); empty picks one from the content.
type Slide struct {
	Layout   string      `json:"layout,omitempty"`
	Title    string      `json:"title,omitempty"`
	Subtitle string      `json:"subtitle,omitempty"`
	Bullets  []string    `json:"bullets,omitempty"`
	Text     string      `json:"text,omitempty"`
	Table    *SlideTable `json:"table,omitempty"`
	Chart    *SlideChart `json:"chart,omitempty"`
	Image    *SlideImage `json:"image,omitempty"`
	Notes    string      `json:"notes,omitempty"`
}

// SlideTable is a table on a slide (the same column forms as a Word table).
type SlideTable struct {
	Columns []Column `json:"columns"`
	Rows    [][]any  `json:"rows"`
}

// ChartSeries is one series of a chart.
type ChartSeries struct {
	Name   string    `json:"name"`
	Values []float64 `json:"values"`
}

// SlideChart is a native (editable) chart: type bar | column | line | pie.
type SlideChart struct {
	Type       string        `json:"type,omitempty"`
	Title      string        `json:"title,omitempty"`
	Categories []string      `json:"categories"`
	Series     []ChartSeries `json:"series"`
}

// SlideImage is a picture: DataBase64 (png or jpeg) or Path (a drive file the caller resolves into Data).
type SlideImage struct {
	Alt        string `json:"alt,omitempty"`
	DataBase64 string `json:"data_base64,omitempty"`
	Path       string `json:"path,omitempty"`
	Data       []byte `json:"-"`
}

// Deck is the model of a presentation.
type Deck struct {
	Title  string  `json:"title,omitempty"`
	Slides []Slide `json:"slides"`
}

// ParseDeck reads the model from the JSON-decoded tool argument and normalizes it.
func ParseDeck(raw any) (Deck, error) {
	var d Deck
	switch v := raw.(type) {
	case nil:
		return d, bad("document is required")
	case string:
		if err := json.Unmarshal([]byte(v), &d); err != nil {
			return d, bad("document must be an object")
		}
	default:
		b, err := json.Marshal(v)
		if err != nil {
			return d, bad("document must be an object")
		}
		if err := json.Unmarshal(b, &d); err != nil {
			return d, bad("document is malformed: %s", shorten(err.Error(), 160))
		}
	}
	return d, d.Normalize()
}

// IsDeck tells whether a document argument describes a deck (it has slides and no sheets or blocks).
func IsDeck(raw any) bool {
	m, ok := raw.(map[string]any)
	if !ok {
		return false
	}
	_, has := m["slides"]
	return has
}

// Normalize cleans text and enforces every limit.
func (d *Deck) Normalize() error {
	d.Title = oneLine(d.Title, MaxTitleRunes)
	if len(d.Slides) == 0 {
		return bad("the presentation needs at least one slide (slides)")
	}
	if len(d.Slides) > MaxSlides {
		return bad("at most %d slides", MaxSlides)
	}
	total := 0
	for i := range d.Slides {
		n, err := d.Slides[i].normalize(i + 1)
		if err != nil {
			return err
		}
		total += n
	}
	if total > MaxDeckRunes {
		return bad("the text of the presentation is too long")
	}
	return nil
}

func (s *Slide) normalize(n int) (int, error) {
	s.Layout = oneLine(s.Layout, 80)
	s.Title = oneLine(s.Title, 300)
	s.Subtitle = oneLine(s.Subtitle, 300)
	s.Text = shorten(cleanText(s.Text), MaxTextRunes)
	s.Notes = shorten(cleanText(s.Notes), MaxNotesRunes)
	if len(s.Bullets) > MaxSlideBullets {
		return 0, bad("slide %d: at most %d bullets", n, MaxSlideBullets)
	}
	total := utf8.RuneCountInString(s.Title + s.Subtitle + s.Text + s.Notes)
	for i, b := range s.Bullets {
		lead := len(b) - len(strings.TrimLeft(b, " \t"))
		b = oneLine(b, 500)
		if lead >= 2 { // an indented bullet is a sub-bullet
			b = "\t" + b
		}
		s.Bullets[i] = b
		total += utf8.RuneCountInString(b)
	}
	if t := s.Table; t != nil {
		if len(t.Rows) > MaxSlideTableRow {
			return 0, bad("slide %d: a table on a slide has at most %d rows", n, MaxSlideTableRow)
		}
		if _, err := normalizeTable(&t.Columns, &t.Rows, fmt.Sprintf("table of slide %d", n)); err != nil {
			return 0, err
		}
		if len(t.Columns) > MaxSlideTableCol {
			return 0, bad("slide %d: a table on a slide has at most %d columns", n, MaxSlideTableCol)
		}
		if len(t.Columns) == 0 {
			s.Table = nil
		}
	}
	if c := s.Chart; c != nil {
		c.Type = strings.ToLower(strings.TrimSpace(c.Type))
		switch c.Type {
		case "", "column", "bar", "columns":
			c.Type = "column"
		case "line", "pie", "barh":
		case "horizontal_bar", "hbar":
			c.Type = "barh"
		default:
			return 0, bad("slide %d: chart type must be column, barh, line or pie", n)
		}
		c.Title = oneLine(c.Title, 200)
		if len(c.Categories) == 0 || len(c.Categories) > MaxChartCats {
			return 0, bad("slide %d: a chart needs between 1 and %d categories", n, MaxChartCats)
		}
		if len(c.Series) == 0 || len(c.Series) > MaxChartSeries {
			return 0, bad("slide %d: a chart needs between 1 and %d series", n, MaxChartSeries)
		}
		for i := range c.Categories {
			c.Categories[i] = oneLine(c.Categories[i], 100)
		}
		for i := range c.Series {
			c.Series[i].Name = oneLine(c.Series[i].Name, 100)
			if c.Series[i].Name == "" {
				c.Series[i].Name = fmt.Sprintf("Serie %d", i+1)
			}
			if len(c.Series[i].Values) != len(c.Categories) {
				return 0, bad("slide %d: series %q has %d values for %d categories", n, c.Series[i].Name, len(c.Series[i].Values), len(c.Categories))
			}
			for _, v := range c.Series[i].Values {
				if v != v || v > 1e15 || v < -1e15 {
					return 0, bad("slide %d: a chart value is not a usable number", n)
				}
			}
		}
	}
	if im := s.Image; im != nil {
		if im.DataBase64 != "" {
			b, err := base64.StdEncoding.DecodeString(im.DataBase64)
			if err != nil {
				return 0, bad("slide %d: data_base64 of the image is not valid base64", n)
			}
			im.Data = b
			im.DataBase64 = ""
		}
		if len(im.Data) > MaxSlideImage {
			return 0, bad("slide %d: the image is larger than %d MB", n, MaxSlideImage>>20)
		}
		im.Alt = oneLine(im.Alt, 300)
		if len(im.Data) == 0 && im.Path == "" {
			return 0, bad("slide %d: image needs data_base64 or a drive path", n)
		}
	}
	return total, nil
}
