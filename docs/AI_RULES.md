# AI DEVELOPMENT RULES

Antes de gerar qualquer código entenda e:

1. Ler AGENTS_RULES.md
2. Ler PROJECT_CONTEXT.md
3. Ler ARCHITECTURE.md
4. Ler TASKS.md atualizando o que ja foi finalizado
5. Ler PROGRESS.md
6. Ler ROADMAP.md

---

# Critical Rules

Nunca gerar soluções monolíticas.

Sempre separar em módulos.

Exemplo:

jarvis/

├── brain/
├── memory/
├── voice/
├── vision/
├── agents/
├── skills/
├── automation/
├── integrations/
└── ui/

---

# Phase Discipline

A IA deve trabalhar exclusivamente na fase atual.

É proibido implementar componentes de fases futuras.

Exemplo:

Durante PHASE 1:

✅ Chat
✅ Contexto
✅ IA

❌ Voz
❌ OCR
❌ Mouse
❌ Agentes
❌ Skills

A evolução do sistema deve seguir estritamente a ordem definida em ROADMAP.md.

Toda funcionalidade deve:

- Ser testável
- Ser substituível
- Possuir logs
- Possuir tratamento de erros

---

Nunca remover funcionalidades existentes sem justificativa.

---

Sempre propor:

- melhorias
- refatorações
- otimizações quando identificar oportunidades.

---

# Regra de entrega: testes manuais

Depois de toda implementação nova, criar um plano de teste manual para o usuário validar.

O plano fica em `test_plans/PHASE_<N>_<NOME>.md` e contém:

- Pré-requisitos: flags, `.env`, provedor de modelo e comandos para iniciar o app.
- Casos de teste numerados (`TC-01`, ...) com passos e resultado esperado.
- Tabela de registro de resultado (data, aprovado/reprovado, observação).

O plano manual é parte da entrega. Não fechar a implementação sem ele.
Atualizar o plano quando o comportamento mudar.
