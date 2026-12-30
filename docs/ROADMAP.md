# DEVELOPMENT ROADMAP

Este roadmap define a ordem oficial de implementação.

Nenhuma fase deve ser iniciada antes da conclusão da fase anterior.

---

# PHASE 0 - FOUNDATION

Objetivo:

Criar toda a infraestrutura base do sistema.

Entregáveis:

- Estrutura de diretórios
- Configuração do projeto
- Logging
- Configuração (.env)
- Banco SQLite
- Sistema de testes
- README

Resultado esperado:

Base estável para evolução futura.

---

# PHASE 1 - CORE CHAT ASSISTANT

Objetivo:

Criar o primeiro Jarvis funcional por texto.

Entregáveis:

- Interface de chat
- Histórico de conversa
- Integração com IA
- Router de modelos
- Gerenciamento de contexto
- FastAPI inicial

Resultado esperado:

Usuário conversa com Jarvis via texto.

---

# PHASE 2 - MEMORY SYSTEM

Status: concluída em 30/12/2026. Preferências pessoais e base de conhecimento
(projetos, documentos, rotinas e conhecimentos aprendidos) implementadas em
`jarvis/memory/knowledge_base.py` e no `MemoryManager`.

Objetivo:

Permitir memória persistente.

Entregáveis:

- Memória de curto prazo
- Memória de longo prazo
- Perfis de usuário
- Armazenamento de conhecimento
- Banco vetorial
- Busca semântica

Resultado esperado:

Jarvis lembra informações e aprende ao longo do tempo.

---

# PHASE 3 - VOICE ASSISTANT

Objetivo:

Adicionar comunicação por voz.

Entregáveis:

- Speech-to-Text
- Text-to-Speech
- Wake Word
- Conversação contínua

Resultado esperado:

Interação natural por voz.

---

# PHASE 4 - VISION SYSTEM

Objetivo:

Permitir que Jarvis enxergue a tela.

Entregáveis:

- Captura de tela
- OCR
- Leitura de imagens
- Identificação de interfaces

Resultado esperado:

Jarvis compreende informações visuais.

---

# PHASE 5 - COMPUTER CONTROL

Status: concluída e validada em 16/12/2026. A validação manual no Windows está
em `test_plans/PHASE_5_EXECUTION_REPORT.md`.

Objetivo:

Permitir controlar o Windows.

Entregáveis:

- Controle de mouse
- Controle de teclado
- Manipulação de janelas
- Automação de programas

Resultado esperado:

Jarvis executa tarefas diretamente no computador.

---

# PHASE 6 - WEB INTELLIGENCE

Status: implementada conforme `docs/PHASE_6_PLAN.md`: busca web, data/hora,
leitura de páginas, pesquisa aprofundada, múltiplas fontes, comparação e
salvar descobertas na memória (flags novas ligadas por padrão).
Validação manual concluída em 26/12/2026 (TC-01 a TC-16 e 10
perguntas reais; falhas corrigidas e revalidadas no mesmo dia, ver
`docs/PROGRESS.md`). A atualização da base de conhecimento consolidada foi
concluída em 30/12/2026: `refresh_knowledge_base`, comando no chat e
`POST /api/knowledge/refresh`.

Objetivo:

Adicionar conhecimento atualizado.

Entregáveis:

- Pesquisa web
- Resumo de páginas
- Extração de informações
- Análise de conteúdo

Resultado esperado:

Jarvis responde usando dados atuais da internet.

---

# PHASE 7 - EXTERNAL INTEGRATIONS

Objetivo:

Integrar serviços externos.

Entregáveis:

- WhatsApp
- Gmail
- Google Calendar
- Google Workspace
- GitHub
- OneDrive
- Home Assistant

Resultado esperado:

Jarvis interage com plataformas externas.

---

# PHASE 8 - SKILL SYSTEM

Objetivo:

Criar sistema extensível de habilidades.

Entregáveis:

- Skill Loader
- Skill Registry
- Instalação de skills
- Atualização de skills

Resultado esperado:

Novas capacidades podem ser adicionadas sem alterar o núcleo.

---

# PHASE 9 - AGENT SYSTEM

Objetivo:

Criar agentes especializados.

Entregáveis:

- Planner Agent
- Research Agent
- Coding Agent
- Memory Agent
- Automation Agent

Resultado esperado:

Jarvis delega tarefas para especialistas.

---

# PHASE 10 - SELF IMPROVEMENT

Objetivo:

Permitir evolução controlada.

Entregáveis:

- Avaliação de desempenho
- Ajustes de prompt
- Sugestões de melhorias
- Criação assistida de skills

Resultado esperado:

Jarvis melhora continuamente de forma segura.

---

# PHASE 11 - PERSONAL AI OPERATING SYSTEM

Objetivo:

Versão completa do sistema.

Entregáveis:

- Voz
- Memória
- Visão
- Automação
- Pesquisa web
- Skills
- Multiagentes
- Aprendizado contínuo

Resultado esperado:

Assistente pessoal autônomo inspirado no conceito do JARVIS.
