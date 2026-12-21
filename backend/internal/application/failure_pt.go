package application

import "fmt"

const platformFaultPT = "O serviço de IA não está disponível por um problema do nosso lado; já fomos avisados. As tarefas pendentes ficam em espera: tente de novo mais tarde."

// phrasePT is Phrase in Brazilian Portuguese: what happens and what to do, never the raw error.
func phrasePT(f Failure) string {
	platform := f.KeySource == KeyPlatform
	switch f.Code {
	case FailAuth:
		if platform {
			return platformFaultPT
		}
		return "A chave do seu provedor de IA deixou de funcionar (inválida, expirada ou revogada): revise-a em Ajustes → Modelo de IA; as tarefas pendentes ficam em espera."
	case FailNoBalance:
		if platform {
			return platformFaultPT
		}
		return "O seu provedor de IA ficou sem saldo: recarregue a conta ou escolha outro modelo em Ajustes → Modelo de IA (ou digite /modelo); as tarefas pendentes ficam em espera."
	case FailModelNotFound:
		if platform {
			return platformFaultPT
		}
		return "O modelo de IA escolhido não existe ou não é permitido para a sua chave: escolha outro em Ajustes → Modelo de IA; as tarefas pendentes ficam em espera."
	case FailNoAllowed:
		return "A política da sua organização não permite nenhum dos provedores de IA configurados: revise os provedores permitidos em Ajustes → Modelo de IA; as tarefas pendentes ficam em espera."
	case FailDeptModel:
		return "O modelo do seu departamento não está disponível agora. Tente em alguns minutos ou avise a TI."
	case FailZeroRetention:
		return "Estes dados exigem retenção zero e nenhum provedor de IA permitido pode garanti-la: nada foi enviado. Peça ao compliance que confirme o contrato de retenção zero do provedor em Ajustes → Proteção de dados, ou que permita um provedor que a cumpra."
	case FailRegionBlocked:
		return "Os dados da sua empresa só podem ser processados nas regiões que ela escolheu, e nenhum provedor de IA permitido trabalha nelas: nada foi enviado. Peça a quem administra que declare a região do provedor ou permita um dessas regiões em Ajustes → Proteção de dados."
	case FailDataKeyRevoked:
		return "A empresa revogou a chave que protege seus dados, então eles não podem ser lidos nem processados por enquanto. Para recuperá-los, quem administra deve restaurar a chave no sistema de chaves e reconectá-la em Ajustes → Proteção de dados."
	case FailRateLimited:
		return "O provedor de IA recebeu pedidos demais em pouco tempo. Aguarde um momento e tente de novo."
	case FailUnavailable:
		return "O provedor de IA não responde ou está sobrecarregado. Tente de novo em alguns minutos."
	case FailContentBlocked:
		return "O provedor de IA recusou o conteúdo deste trabalho. Reformule o pedido e tente de novo."
	case FailTimeout:
		return "O modelo demorou demais para responder. Tente de novo; se o trabalho for grande, divida-o em partes."
	case FailBadOutput:
		return "O modelo devolveu uma resposta vazia ou inválida. Tente de novo."
	case FailCallBudget:
		return "A chamada custaria mais do que o teto de orçamento permite (foi estimada antes de enviar e nada foi enviado): aumente o teto ou simplifique a tarefa."
	case FailOrgBudget:
		return "Trabalho interrompido: o orçamento da organização acabou; as tarefas pendentes ficam bloqueadas até que seja ampliado."
	case FailRuntimeDown:
		return "O serviço dos agentes não responde neste momento. Tente de novo em alguns minutos."
	case FailCanceled:
		return "O trabalho foi cancelado."
	}
	if f.Ref == "" {
		return "Não foi possível concluir."
	}
	return fmt.Sprintf("Não foi possível concluir. Referência %s.", f.Ref)
}
