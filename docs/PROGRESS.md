# PROGRESS

Registro do estado atual do projeto, decisões tomadas e próximos passos.
Leia junto com PROJECT_CONTEXT.md, ARCHITECTURE.md, ROADMAP.md, AI_RULES.md e TASKS.md para entender o projeto e seu status antes de qualquer decisão.

---

# Fase atual

PHASE 5 - COMPUTER CONTROL: primeira rodada implementada em 12/12/2026.
Auditoria corretiva 02 encerrada em 07/12/2026 (ver seção própria e
`docs/AUDITORIA_CORRETIVA_02.md`). O plano da fase está em
`docs/PHASE_5_PLAN.md`.

---

# Auditoria corretiva 02 - encerrada (07/12/2026)

Backlog completo (A-01 a Q-03) corrigido e validado. Relatório detalhado,
com status por tarefa e comandos executados, em
[`docs/AUDITORIA_CORRETIVA_02.md`](AUDITORIA_CORRETIVA_02.md), seção 11.

Validação final desta data:

- `python -m pytest -q` - **229 passed**, exit 0 (34,10 s)
- `npx tsc --noEmit` - exit 0
- `npx vitest run` - **35 passed** (5 arquivos), exit 0
- `npm run build` - exit 0
- `POST /api/vision/capture` - **200**, PNG 1366x768

Isolamento de dados dos testes: `tests/api_fixtures.py` usa `data/e2e/`
(`JARVIS_E2E_DATA`/`JARVIS_E2E_DB`/`JARVIS_E2E_MEMORY`/`JARVIS_E2E_CHROMA`);
nenhuma execução de teste grava em `data/jarvis.db`, `data/memory` ou
`data/chroma`.

Pendências registradas (não bloqueiam o escopo): execução remota do CI,
instalacao em venv limpo, teste automatizado de shutdown e validacao manual
com microfone real.

## Estado em 12/12/2026

- `python -m pytest -q`: **273 passed** (44 testes novos de automação e do
  shutdown do servidor).
- `npx tsc --noEmit`, `npx vitest run` (**35 passed**) e `npm run build`: exit 0.
- Teste automático de shutdown criado em `tests/test_server_shutdown.py`.
- `npx playwright test` (CI=1): **67 passed** de 69. As duas falhas eram do
  dublê de IA (`tests/api_fixtures.py`); depois da correção, MS-06, MS-08 e
  MS-10 passaram. MS-11 passou na repetição (flaky por lentidão).
- Instalação em venv limpo com `pip install -e ".[dev,voice,vision]"`: exit 0.
  As importações de `jarvis`, `fastapi`, `chromadb`, `faster_whisper`, `mss`,
  `easyocr` e `sentence_transformers` funcionam; `pip check` está limpo.
- Execução remota do CI não confirmada: o `gh` local não está autenticado.
- Teste com microfone real continua manual e depende do usuário.

---

# Concluído

- Estrutura de diretórios modular (`jarvis/` com `core/`, `database/`, `memory/` e `voice/`)
- `requirements.txt`, `requirements-dev.txt`, `pyproject.toml`
- `.env.example` e `.gitignore`
- Repositório git local inicializado (sem commits)
- Configuração: `jarvis/core/config.py`
- Logs: `jarvis/core/logger.py`
- Tratamento global de erros: `jarvis/core/errors.py`
- SQLite + migrações: `jarvis/database/connection.py`, `migrator.py`, `events.py`, `migrations/0001_initial.sql`
- Inicialização: `jarvis/core/bootstrap.py`, `jarvis/__main__.py`
- Testes: `tests/` (api_errors, config, conversation_manager, streaming, sessões, ws, voz, memória, visão, remediation)
- `README.md`
- **Fase 1 concluída: 100%** - Chat funcional com todos os provedores de IA
- **Fase 2 concluída: 100%** - Memory System com MemoryStore e MemoryManager integrado
- **Fase 3 concluída: 100%** - Voice Assistant com STT, TTS, wake word e conversa por voz
- **Restauração da base concluída** - Testes alinhados ao código atual, 229 casos passando (pytest, revalidado em 07/12/2026), dependências de voz adicionadas ao requirements.txt
- **Auditoria corretiva 02 concluída (07/12/2026)** - 21 tarefas (A-01 a Q-03) validadas; 229 testes Python, 35 de frontend e 38 casos E2E
- **Testes de voz adicionados** - 5 arquivos de teste (`tests/test_stt_service.py`, `tests/test_tts_endpoint.py`, `tests/voice-tests/test_wake_word.py`, `tests/test_voice_analysis.py`, `tests/voice-tests/test_voice_conversation_session.py`) com mocks para todos os motores de voz
- **Correção de importação** - voice_conversation.py corrigido de `jarvoice` para `jarvis.voice`

---

# PHASE 1 - CORE CHAT ASSISTANT

## Implementado

- API FastAPI para criar sessões, enviar mensagens e consultar histórico.
- Conversation Manager, PromptBuilder, SessionManager e ModelRouter.
- Cliente IA com modelo principal e fallback. O prompt de sistema é enviado ao modelo.
- Interface web com conversas, histórico, estados de envio e erro.
- Validação de entrada e respostas HTTP para sessão inexistente e IA indisponível.
- Proteção contra hosts não confiáveis e corpos HTTP acima de 64 KiB.
- A API valida o endereço do cliente e aceita apenas origens de loopback.
- IA limitado a IP literal de loopback, sem proxies nem redirecionamentos; respostas limitadas a 2048 tokens e 1 MiB.
- Limites de 50 sessões, 200 mensagens por sessão e 20 mensagens por contexto do modelo.
- Criação de sessão sincronizada e histórico ordenado por atividade recente; o primeiro envio define o título.
- Turnos serializados por sessão; mensagens são salvas apenas após resposta do modelo. Reenvios com o mesmo identificador são idempotentes na sessão entre 1.000 IDs retidos; chave retida reutilizada com outro texto retorna conflito.
- Execução local via Uvicorn; o bootstrap roda na inicialização da API.
- **Memory System integrado**: MemoryStore com memória de sessão, perfis de usuário e busca de histórico

## Limites e validação pendente

- Sessões e mensagens agora têm persistência JSON no `jarvis/data/memory/`
- A API e o fallback foram testados com respostas controladas
- A interface foi aberta no navegador em desktop; o viewport móvel não teve rolagem horizontal e manteve o histórico acessível
- Botões do histórico mantêm largura legíve; respostas novas usam uma região de anúncio acessível
- Com IA indisponível, a interface mantém o texto para nova tentativa e não exibiu nem salvou um turno incompleto
- Respostas novas são anunciadas por uma região acessível; histórico carregado não é anunciado em massa
- **Memory System ativo**: perfis de usuário, histórico pesquisável e context summary disponíveis

---

# PHASE 2 - MEMORY SYSTEM

## Implementado

- MemoryStore com persistência JSON para memória de sessão e perfis de usuário
- MemoryManager como fachada de integração com ConversationManager
- ConversationManager integrado com hooks de remember/recall
- save_user_profile/get_user_profile com merge de atributos
- search_history com busca case-insensitive
- get_all_context para contexto completo da sessão

---

# PHASE 3 - VOICE ASSISTANT

## Implementado

- Speech-to-Text (STT) com faster-whisper em `jarvis/voice/stt.py`
- Text-to-Speech (TTS) com piper-tts em `jarvis/voice/tts.py`
- Wake Word detection em `jarvis/voice/wake_word.py`
- VoiceConversation integrado com ConversationManager em `jarvis/voice/voice_conversation.py`
- Utilitários de áudio (gravação, conversão, validação) em `jarvis/voice/audio_utils.py`
- Dependências instaladas: faster-whisper 1.2.1, piper-tts 1.8.0

## Pendente (ajuste futuro)

- Busca vetorial (ChromaDB) - Phase 2 ajuste futuro
- Interrupção por voz - Pendente
- Command Queue - Pendente

---

# Decisões técnicas

- Configuração com `pydantic-settings`, prefixo `JARVIS_`, leitura de `.env` na raiz. Caminhos relativos resolvidos a partir da raiz do projeto (não do diretório atual).
- `Settings` não cria diretórios ao ser instanciado; `ensure_directories()` é chamado pelo bootstrap.
- `get_settings()` usa `lru_cache`; testes usam `load_settings(_env_file=None, ...)` para isolamento.
- Logs na stdlib `logging`, apenas no logger `jarvis` (não no root). Console + `RotatingFileHandler` UTF-8. `setup_logging` é idempotente (handlers marcados com `_jarvis_handler`).
- `sys.excepthook` e `threading.excepthook` registram exceções não tratadas como CRITICAL em `jarvis.errors`.
- Hierarquia de erros: `JarvisError` -> `ConfigurationError`, `DatabaseError`.
- SQLite via `sqlite3` da stdlib, PRAGMAs `foreign_keys=ON` e `journal_mode=WAL`, `row_factory=sqlite3.Row`.
- Migrações: arquivos `NNNN_nome.sql`; cada uma roda em transação própria dentro de `executescript` (BEGIN ... INSERT em schema_migrations ... COMMIT). Arquivos de migração não devem conter BEGIN/COMMIT.
- `schema_migrations` é criada pelo próprio migrator (não pela 0001), pois precisa existir antes da primeira migração.
- `system_events` (criada na 0001) registra o evento de startup a cada boot.
- Ordem do bootstrap: config -> diretórios -> logs -> excepthook -> migrações -> evento de startup.
- `python -m jarvis` retorna 0 em sucesso e 1 em erro de configuração/inicialização.

---

# Validação da PHASE 0

1. Execução de testes confirmada:
   ```powershell
   python -m pytest -q
   ```
   Resultado: (100% dos testes passando).
2. Smoke test do bootstrap confirmada:
   ```powershell
   python -m jarvis
   ```
   Resultado: inicialização concluída com sucesso e registro de startup no banco.
3. Escopo mantido: **FastAPI permanece na PHASE 1 (concluída)**. A base da fase 0 foi concluída sem incluir API web, e o roadmap já considera a API como parte do primeiro assistente funcional.
4. Voice Assistant inicializado: importações de `jarvis.voice` funcionam corretamente.

---

# Concluído

- Busca vetorial (ChromaDB) implementada para aprimorar Memory System com embeddings e similaridade semântica
- Módulo `jarvis/memory/vector_store.py` criado com classe VectorStore para busca semântica
- Método `MemoryManager.semantic_search()` adicionado para busca de memória contextual
- Dependência `chromadb>=1.0,<2` adicionada ao `requirements.txt`
- Todos os testes de memória passando (5/5)
- App inicializável via `python -m jarvis` - validado

---

# Fase atual (histórico)

PHASE 4 - VISION SYSTEM: captura de tela, OCR e leitura de imagens implementados; captura integrada à interface e interpretação multimodal no cérebro (D-03 da auditoria corretiva 02, encerrada em 07/12/2026).

### Concluído

- Módulo `jarvis/vision/__init__.py` criado com exportações de todas as classes
- `jarvis/vision/screenshot.py` - Captura de tela usando mss (ScreenCapture class)
- `jarvis/vision/ocr.py` - Processamento OCR usando EasyOCR (EasyOCRProcessor class, OCRResult dataclass)
- `jarvis/vision/image_reader.py` - Leitura e metadados de imagem usando PIL (ImageReader class, ImageMetadata dataclass)
- Dependências instaladas: mss, easyocr, pillow
- Todos os 3 módulos vision importam e inicializam corretamente

### Pendente

- Captura de janela específica
- Captura de múltiplos monitores
- Tesseract como alternativa de OCR
- Leitura de documentos
- Identificação de elementos visuais
- Interpretação de telas
- Integração com Memory System para busca visual

### Pending from Phase 3

- Busca vetorial (ChromaDB) - Concluída na Phase 0.5

---

# Próximo passo

Concluir a validação manual da Fase 5 em uma sessão gráfica real do Windows.
Depois, avaliar a abertura da PHASE 6 do ROADMAP.md em documento próprio.
Resolver as pendências de validação: execução remota do CI, instalação em venv
limpo e teste manual com microfone real.
