package postgres

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/voice"
)

// What a company decides about voice (migration 1640).

type voiceSettings struct{ s *Store }

// VoiceSettings adapts the Store to voice.SettingsStore.
func (s *Store) VoiceSettings() voice.SettingsStore { return voiceSettings{s} }

func scanVoiceSettings(r scanner) (voice.Settings, error) {
	var v voice.Settings
	err := r.Scan(&v.Enabled, &v.UIControl, &v.ServerSpeech, &v.UpdatedBy, &v.UpdatedAt)
	v.UpdatedAt = v.UpdatedAt.UTC()
	return v, err
}

func (p voiceSettings) Get(ctx context.Context, orgID string) (voice.Settings, bool, error) {
	v, err := one(ctx, p.s, orgID, scanVoiceSettings, `SELECT enabled, ui_control, server_speech, updated_by, updated_at
		FROM org_voice_settings WHERE org_id=$1`, orgID)
	if errors.Is(err, pgx.ErrNoRows) {
		return voice.Settings{}, false, nil
	}
	return v, err == nil, err
}

func (p voiceSettings) Put(ctx context.Context, orgID string, v voice.Settings) error {
	return p.s.exec(ctx, orgID, `INSERT INTO org_voice_settings (org_id, enabled, ui_control, server_speech, updated_by, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6)
		ON CONFLICT (org_id) DO UPDATE SET enabled=EXCLUDED.enabled, ui_control=EXCLUDED.ui_control,
			server_speech=EXCLUDED.server_speech, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
		orgID, v.Enabled, v.UIControl, v.ServerSpeech, v.UpdatedBy, v.UpdatedAt)
}
