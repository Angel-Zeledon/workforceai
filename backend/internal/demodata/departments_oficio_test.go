package demodata

import "testing"

// The three oficio sets plant exactly the announced differences, re-read from the files, in every language.
func TestOficioSetsPlantTheAnnouncedDifferences(t *testing.T) {
	names := map[string]map[string]string{
		"es": {"stmt": "extracto_banco.csv", "reg": "registro_beneficiarios.csv", "batch": "lote_de_pagos.csv", "pop": "poblacion_pagos.csv", "acts": "acciones_correctivas.csv", "att": "atestacion_politica.csv", "sop": "procedimientos.csv", "tr": "matriz_capacitacion.csv"},
		"en": {"stmt": "bank_statement.csv", "reg": "payee_register.csv", "batch": "payment_batch.csv", "pop": "payments_population.csv", "acts": "corrective_actions.csv", "att": "policy_attestation.csv", "sop": "procedures.csv", "tr": "training_matrix.csv"},
		"pt": {"stmt": "extrato_banco.csv", "reg": "cadastro_beneficiarios.csv", "batch": "lote_de_pagamentos.csv", "pop": "populacao_pagamentos.csv", "acts": "acoes_corretivas.csv", "att": "atestacao_politica.csv", "sop": "procedimentos.csv", "tr": "matriz_treinamento.csv"},
	}
	for loc, n := range names {
		get := func(prof, key string) [][]string {
			s, err := GenerateDepartment(prof, Params{Locale: loc})
			if err != nil {
				t.Fatal(err)
			}
			for _, f := range s.Files {
				if f.Name == PracticePrefixOf(loc)+n[key] {
					return parseCSV(t, f.Data)
				}
			}
			t.Fatalf("%s: no file %s", loc, n[key])
			return nil
		}
		// the statement runs from its opening balance
		var bal int64
		for i, r := range get("treasury", "stmt")[1:] {
			if i == 0 {
				bal = hundredths(t, r[5])
				continue
			}
			bal += hundredths(t, orZero(r[4])) - hundredths(t, orZero(r[3]))
			if hundredths(t, r[5]) != bal {
				t.Fatalf("%s: statement balance breaks at row %d", loc, i)
			}
		}
		// the batch: one account differs from the register, one invoice is repeated
		reg := map[string]string{}
		for _, r := range get("treasury", "reg")[1:] {
			reg[r[0]] = r[1]
		}
		changed, seen, dup := 0, map[string]bool{}, 0
		for _, r := range get("treasury", "batch")[1:] {
			if reg[r[2]] != r[3] {
				changed++
			}
			if seen[r[1]] {
				dup++
			}
			seen[r[1]] = true
		}
		if changed != TreasuryChangedAccounts || dup != TreasuryDuplicatePayments {
			t.Fatalf("%s: changed=%d dup=%d", loc, changed, dup)
		}
		same := 0
		for _, r := range get("compliance_audit", "pop")[1:] {
			if r[3] == r[4] {
				same++
			}
		}
		if same != AuditControlDeficiencies {
			t.Fatalf("%s: same-person approvals = %d", loc, same)
		}
		overdue := 0
		for _, r := range get("compliance_audit", "acts")[1:] {
			if r[3] < practiceNow && r[4] != map[string]string{"es": "cerrada", "en": "closed", "pt": "fechada"}[loc] {
				overdue++
			}
		}
		if overdue != AuditOverdueActions {
			t.Fatalf("%s: overdue actions = %d", loc, overdue)
		}
		expired := 0
		for _, r := range get("quality_ehs", "sop")[1:] {
			if r[4] < practiceNow {
				expired++
			}
		}
		exp2 := 0
		for _, r := range get("quality_ehs", "tr")[1:] {
			if r[3] < practiceNow {
				exp2++
			}
		}
		if expired != QualityExpiredSOPs || exp2 != QualityExpiredTraining {
			t.Fatalf("%s: expired sops=%d training=%d", loc, expired, exp2)
		}
	}
}

func orZero(s string) string {
	if s == "" {
		return "0"
	}
	return s
}
