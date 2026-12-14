package voice

import (
	"context"
	"sync"
	"time"
)

// Settings is what the company decides about voice (Ajustes › Voz). The person's own choices (language, voice, whether
// answers are spoken) live on their device: they are not company data.
type Settings struct {
	// Enabled: the voice button and the voice mode exist for the company's people.
	Enabled bool `json:"enabled"`
	// UIControl: the assistant of the interface (go to a screen, fill fields by voice or by text).
	UIControl bool `json:"ui_control"`
	// ServerSpeech: answers may be read aloud by the platform's voice (a speech provider chosen by the department's data
	// policy). Off: only the browser's own voice, which never leaves the device.
	ServerSpeech bool      `json:"server_speech"`
	UpdatedBy    string    `json:"updated_by,omitempty"`
	UpdatedAt    time.Time `json:"updated_at,omitempty"`
}

// DefaultSettings is a company that never touched the page: voice and interface control on, the platform voice off
// (reading an answer to a provider is a decision of the company).
func DefaultSettings() Settings { return Settings{Enabled: true, UIControl: true} }

// SettingsStore keeps the settings (memory, or Postgres: migration 1640). No row = DefaultSettings.
type SettingsStore interface {
	Get(ctx context.Context, org string) (Settings, bool, error)
	Put(ctx context.Context, org string, s Settings) error
}

// MemorySettings is the in-memory store (tests and the demo without a database).
type MemorySettings struct {
	mu sync.Mutex
	m  map[string]Settings
}

func (s *MemorySettings) Get(_ context.Context, org string) (Settings, bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	v, ok := s.m[org]
	return v, ok, nil
}

func (s *MemorySettings) Put(_ context.Context, org string, v Settings) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.m == nil {
		s.m = map[string]Settings{}
	}
	s.m[org] = v
	return nil
}

// Speaker reads text aloud through the platform's provider policy (the runtime).
type Speaker interface {
	// Check says why the department cannot use the platform voice ("" = it can).
	Check(ctx context.Context, org, office string) string
	Speak(ctx context.Context, org, office, text, lang, voice string) (audio []byte, mime string, err error)
}

// MaxSpeakRunes bounds what is read aloud: a spoken summary, not a document.
const MaxSpeakRunes = 1500
