// A small route for tests and for the demo (mock) mode ONLY: the real content lives in src/content/capacitacion/*.json
// and is written elsewhere. It is never part of a production build (content.ts only imports it when MOCK is on).
import type { Ruta } from "./types";

const q = (n: number) => ({ q: `Pregunta de práctica ${n}`, options: ["Correcta", "Otra A", "Otra B"], why: `Porque la ${n} es así.` });

export const FIXTURE_RUTA: Ruta = {
  id: "empleado", nivel: "fundamentos", horas: 1, titulo: "Trabajar con tu agente (ejemplo)",
  resumen: "Ruta de ejemplo para ver las pantallas.", para_quien: "Quien trabaja con su agente.",
  objetivos: ["Pedir un trabajo", "Revisar la respuesta"],
  certificacion: { id: "empleado", titulo: "Usuario certificado de AI Workforce" },
  modulos: [
    { id: "primeros-pasos", titulo: "Primeros pasos", descripcion: "Abre tu chat y pide tu primer trabajo.",
      unidades: [
        { id: "abre-tu-chat", titulo: "Abre tu chat", minutos: 6, tipo: "app", aprenderas: ["Encontrar tu chat", "Escribir un mensaje"],
          bloques: [{ tipo: "texto", texto: "Tu agente vive en el chat. Escribe lo que necesitas como se lo dirías a un compañero." },
            { tipo: "pasos", items: ["Abre el chat", "Escribe tu petición", "Envía"] }, { tipo: "nota", texto: "Cuanto más claro, mejor sale el trabajo." }],
          en_la_app: { ruta: "/asistente", pasos: ["Entra en el chat", "Escribe un saludo"] }, errores: ["Pedir varias cosas en un solo mensaje"] },
        { id: "pide-un-trabajo", titulo: "Pide un trabajo", minutos: 8, tipo: "concepto", aprenderas: ["Dar contexto"],
          bloques: [{ tipo: "texto", texto: "Di qué quieres, para quién y para cuándo." }] },
      ], practica: [q(1), q(2), q(3), q(4)] },
    { id: "revisar", titulo: "Revisar el trabajo", descripcion: "Aprueba o corrige lo que entrega el agente.",
      unidades: [{ id: "aprobar", titulo: "Aprobar o corregir", minutos: 7, tipo: "app", aprenderas: ["Decidir"], bloques: [{ tipo: "texto", texto: "Lo que importa lo apruebas tú." }] }],
      practica: [q(5), q(6), q(7), q(8)] },
  ],
};
