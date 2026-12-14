package commands

import (
	"regexp"
	"strings"
)

// The error messages of the slash commands are written once in Spanish (and English) at the place of the error. These are
// their Portuguese: fixed sentences by exact Spanish text, and sentences with a name in them by pattern.
var failPTTexts = map[string]string{
	"Todavía no hay suficiente conversación para resumir.":                       "Ainda não há conversa suficiente para resumir.",
	"¿Qué debo olvidar? Ejemplo: /memoria olvidar precio":                        "O que devo esquecer? Exemplo: /memoria olvidar preço",
	"No hay recuerdos que coincidan.":                                            "Não há lembranças que correspondam.",
	"Indica el agente o el proyecto, por ejemplo @ventas.":                       "Indique o agente ou o projeto, por exemplo @vendas.",
	"Todavía no hay tareas con traza.":                                           "Ainda não há tarefas com rastro.",
	"Ese agente todavía no tiene trazas.":                                        "Esse agente ainda não tem rastros.",
	"Exportar guarda un archivo en el drive: tu rol no puede escribir archivos.": "Exportar salva um arquivo no drive: o seu papel não pode escrever arquivos.",
	"No hay nada que exportar todavía.":                                          "Ainda não há nada para exportar.",
	"La organización está en modo solo lectura.":                                 "A organização está em modo somente leitura.",
	"Esa sala está ocupada a esa hora.":                                          "Essa sala está ocupada nesse horário.",
	"La reunión no está en un estado que permita eso.":                           "A reunião não está em um estado que permita isso.",
	"Los datos de la reunión no son válidos.":                                    "Os dados da reunião não são válidos.",
	"No hay nada que hacer.":                                                     "Não há nada a fazer.",
	"Esta función no está configurada.":                                          "Esta função não está configurada.",
	"Se agotó el presupuesto para llamar al modelo.":                             "O orçamento para chamar o modelo acabou.",
	"Falta el tema de la reunión.":                                               "Falta o assunto da reunião.",
	"Pega las notas o la ruta de un archivo del drive.":                          "Cole as notas ou o caminho de um arquivo do drive.",
	"El acta se guarda en el drive: tu rol no puede escribir archivos.":          "A ata é salva no drive: o seu papel não pode escrever arquivos.",
	"No hay ninguna reunión en curso o terminada para hacer el acta.":            "Não há nenhuma reunião em andamento ou concluída para fazer a ata.",
	"Falta el cliente: /cliente <nombre>: <tarea>.":                              "Falta o cliente: /cliente <nome>: <tarefa>.",
	"Solo una persona puede preguntar a la ventanilla.":                          "Somente uma pessoa pode perguntar ao balcão de atendimento.",
	"Ese departamento no tiene la ventanilla abierta.":                           "Esse departamento não abriu o balcão de atendimento.",
	"Escribe tu pregunta en pocas palabras (hasta 800 caracteres).":              "Escreva sua pergunta em poucas palavras (até 800 caracteres).",
	"Tu rol no puede hacer ese cambio.":                                          "O seu papel não pode fazer essa alteração.",
	"Indica el agente, por ejemplo @ventas.":                                     "Indique o agente, por exemplo @vendas.",
	"No hay presupuesto para esto: se alcanzó el tope.":                          "Não há orçamento para isto: o teto foi atingido.",
	"No se encontró lo que pides.":                                               "Não encontrei o que você pediu.",
	"No tienes permiso para eso.":                                                "Você não tem permissão para isso.",
	"Algo salió mal al ejecutar el comando.":                                     "Algo deu errado ao executar o comando.",
	"Nombra de 2 a 4 agentes, o ninguno para que elija la asistente.":            "Nomeie de 2 a 4 agentes, ou nenhum para que a assistente escolha.",
	"Todavía no hay un pedido para convertir en plantilla.":                      "Ainda não há um pedido para transformar em modelo.",
	"Ese nombre de habilidad ya está en uso; elige otro.":                        "Esse nome de habilidade já está em uso; escolha outro.",
	"Todavía no hay una tarea terminada de la que aprender.":                     "Ainda não há uma tarefa concluída da qual aprender.",
	"No hay cambios recientes que deshacer.":                                     "Não há alterações recentes para desfazer.",
	"Ese archivo no tiene una versión anterior.":                                 "Esse arquivo não tem uma versão anterior.",
	"Llegaste a tu cupo del mes. Lo que ya estaba en marcha sigue; para pedir algo nuevo, pide más a tu responsable.": "Você atingiu a sua cota do mês. O que já estava em andamento continua; para pedir algo novo, peça mais ao seu responsável.",
	"Hiciste muchas preguntas seguidas. Espera un rato antes de preguntar de nuevo.":                                  "Você fez muitas perguntas seguidas. Aguarde um pouco antes de perguntar de novo.",
}

type failPTPattern struct {
	re *regexp.Regexp
	pt string
}

// A «name» in the Spanish sentence is carried over to the Portuguese one ($1).
var failPTPatterns = []failPTPattern{
	{regexp.MustCompile(`^No encuentro al agente «(.*)»\.$`), "Não encontro o agente «$1»."},
	{regexp.MustCompile(`^No encuentro un agente ni un proyecto «(.*)»\.$`), "Não encontro um agente nem um projeto «$1»."},
	{regexp.MustCompile(`^No conozco el modelo «(.*)»\.$`), "Não conheço o modelo «$1»."},
	{regexp.MustCompile(`^No encuentro al cliente «(.*)»\.$`), "Não encontro o cliente «$1»."},
	{regexp.MustCompile(`^No encuentro el puesto «(.*)»\.$`), "Não encontro o cargo «$1»."},
	{regexp.MustCompile(`^No encuentro la plantilla «(.*)»\.$`), "Não encontro o modelo «$1»."},
	{regexp.MustCompile(`^No encuentro el archivo «(.*)»\.$`), "Não encontro o arquivo «$1»."},
	{regexp.MustCompile(`^No encuentro la habilidad «(.*)»\.$`), "Não encontro a habilidade «$1»."},
	{regexp.MustCompile(`^No encontré nada para «(.*)»\.$`), "Não encontrei nada para «$1»."},
	{regexp.MustCompile(`^«(.*)» puede ser (.*): escribe el nombre completo\.$`), "«$1» pode ser $2: escreva o nome completo."},
	{regexp.MustCompile(`^(.*) no está disponible en este servidor\.$`), "$1 não está disponível neste servidor."},
}

// failPT is the Portuguese of an error message written in Spanish ("" and false when there is none).
func failPT(es string) (string, bool) {
	if v, ok := failPTTexts[es]; ok {
		return v, true
	}
	for _, p := range failPTPatterns {
		if p.re.MatchString(es) {
			return p.re.ReplaceAllString(es, p.pt), true
		}
	}
	if strings.TrimSpace(es) == "" {
		return "", false
	}
	return "", false
}
