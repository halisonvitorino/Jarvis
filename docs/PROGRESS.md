# PROGRESS

Registro do estado atual do projeto, decisões tomadas e próximos passos.
Leia junto com PROJECT_CONTEXT.md, ARCHITECTURE.md, ROADMAP.md, AI_RULES.md e TASKS.md para entender o projeto e seu status antes de qualquer decisão.

---

# Melhoria da latência do chat de voz em cascata (24/12/2026)

Execução do plano `docs/plano-latencia-voz-cascata.md` na branch
`feat/avatar-expressive`.

## O que foi entregue

- **Fase 0** — `jarvis/voice/latency.py` (`LatencyTrace`), marcos
  `audio_end_recebido`, `stt_inicio`, `stt_fim`, `llm_primeiro_delta`, `llm_fim`,
  `tts_inicio`, `tts_fim`, `tts_primeira_frase_fim`, `audio_enviado`. Linha
  `[VOICE-LATENCY]` atrás de `JARVIS_VOICE_LATENCY_LOG` (padrão `false`).
  Frontend loga o TTFA (`audio_end` → `onplay`) com
  `VITE_JARVIS_LATENCY_LOG=1`.
- **Fase 1** — Whisper pré-carregado em thread de fundo
  (`JARVIS_STT_WARMUP`, padrão `true`; falha não derruba o app),
  `JARVIS_STT_BEAM_SIZE` (padrão 5; recomendo 1 no `.env.example`) e
  `JARVIS_STT_CPU_THREADS` (padrão 0 = biblioteca). `CAPTURE_SILENCE_MS`
  1200 → 800 ms.
- **Fase 2** — `jarvis/voice/sentence_splitter.py` (fatiador incremental com
  abreviações, decimais, milhares, reticências, aspas e corte antecipado).
  Canal `speech_audio` no protocolo v1 (`turn_id`, `seq`, `data` base64, `final`).
  O envelope `audio` do avatar vem do mesmo WAV tocado: fim da síntese
  duplicada. Fila de reprodução no frontend (`enqueueSpeech`/`hasPendingSpeech`),
  descarte de áudio de turno cancelado e fallback para `/api/voice/speak` /
  voz do navegador quando nenhum áudio chega. Flag `JARVIS_TTS_STREAMING`
  (padrão `true`; `false` restaura o caminho antigo inteiro).
- **Fase 4** — Modo voz no prompt (`PromptBuilder.voice_instruction`),
  `JARVIS_VOICE_MAX_TOKENS` (padrão 512) e `JARVIS_VOICE_PROVIDER` (provedor
  preferido com fallback para a ordem normal). Turno de texto inalterado.
  Transcrição parcial não foi implementada (opcional e dependente de medição
  no ambiente real).
- **Fase 5** — `jarvis/voice/filler.py` (frases fixas pré-sintetizadas em
  memória, rodízio, no máximo uma por turno, só depois de
  `JARVIS_VOICE_FILLER_DELAY_MS` = 900 ms sem primeiro delta).
  `jarvis/voice/tts_cache.py` cacheia só frases fixas do sistema
  (`Sim, Halison?` e frases de espera), com limite e `clear()`. Flags
  `JARVIS_VOICE_FILLER_ENABLED` e `JARVIS_TTS_CACHE` (padrão `true`).

- **Fase 3** — `jarvis/voice/vad.py` usa o modelo Silero ONNX que já vem
  no `faster-whisper` (via `onnxruntime` já instalado; sem dependência nova).
  O servidor processa os `audio_chunk` em janelas de 32 ms, guarda o estado
  recorrente por fala e decide o endpoint com 600 ms contínuos de silêncio
  depois de 200 ms de fala. Ao encerrar, responde `endpoint {reason: "vad"}`
  e já transcreve; o cliente aborta o microfone sem enviar `audio_end`.
  Blocos atrasados são ignorados. Se o modelo faltar ou falhar, o servidor
  cai no `audio_end` do cliente (RMS + 800 ms). Flag `JARVIS_VOICE_VAD`
  (padrão `false`); `CAPTURE_CHUNK_MS` passou de 250 para 100 ms para o
  endpoint do VAD caber em ≤800 ms. Também atrás de `JARVIS_VOICE_VAD_DEBUG`
  (`[VAD-DEBUG]` por bloco).

## Decisão sobre a Fase 3 (VAD)

O VAD ficou implementado no servidor e **desligado por padrão**
(`JARVIS_VOICE_VAD=false`). Avaliação em 10 comandos PT-BR com fala + ruído
(RMS 0,01), em `scripts/evaluate_vad.py` e detalhada em
[`docs/vad-avaliacao.md`](vad-avaliacao.md):

- Com silêncio de 600 ms: média 658 ms contra 716 ms do endpoint atual
  (ganho de ~58 ms), máximo 740 ms (≤800 ms), sem cortes nos 9 comandos
  típicos (pausas de 300–500 ms preservadas) e sem falso endpoint em ruído só.
- Com 650 ms: média 736 ms, ~20 ms mais lento que o atual; por isso o padrão
  ficou em 600 ms.
- Uma pausa longa de 700 ms corta os dois métodos, então não foi contada como
  ganho nem como regressão.
- **Limitação**: esta sessão não tem microfone real; a comparação foi feita
  com fala TTS + ruído sintético. Como o plano exige 10/10 comandos reais sem
  cortes, a flag continua `false`. Para validar, rode
  `python scripts/evaluate_vad.py --recordings <pasta>` com gravações reais
  ou ligue `JARVIS_VOICE_VAD=true` com `JARVIS_VOICE_VAD_DEBUG=true` e
  confira `[VAD-DEBUG]`; se pausas cortarem, aumente
  `JARVIS_VOICE_VAD_SILENCE_MS` (até 800) ou volte a flag para `false`.

## Validação

- Backend: pytest dos testes de voz, WebSocket, STT/TTS, streaming, filler,
  cache e VAD (`tests/test_voice_vad.py`, 15 testes) — ver saída dos commits
  das fases.
- Frontend: `npx tsc --noEmit`, `npm test` (fila de fala, captura 800 ms) e
  `npx eslint src/lib src/components/avatar` — erros restantes de lint são
  pré-existentes (fins de linha CRLF e 3 regras antigas em `voice.ts`,
  `audio-capture.ts` e `voice.test.ts`).
- **Não coletado**: baseline real de 5 interações com microfone (seção 4 do
  plano) e a validação manual da seção 10. Esta sessão não tem microfone nem
  provedor LLM reais. Rodar com `JARVIS_VOICE_LATENCY_LOG=true` e
  `VITE_JARVIS_LATENCY_LOG=1` antes de comparar ganhos.
- Observação de ambiente: o teste pré-existente
  `test_chat_nao_reproduz_audio_no_servidor` travou neste ambiente também na
  branch sem as mudanças (carga de embeddings/rede); os demais testes de voz
  passaram.

---

# Fase atual

PHASE 5 - COMPUTER CONTROL: primeira rodada implementada em 12/12/2026;
validação manual concluída em 16/12/2026 (ver `test_plans/PHASE_5_EXECUTION_REPORT.md`).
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

## Estado em 16/12/2026 - validação da Fase 5

- `python -m pytest -q`: **320 passed**, exit 0 (60,46 s). Inclui os 90 testes
  de `tests/test_automation_*.py`.
- Validação manual da Fase 5 (seção 5 do plano) concluída em sessão gráfica
  real do Windows: 59 casos executados, 58 aprovados (2 com ressalva) e nenhum
  defeito aberto. Evidências em
  [`test_plans/PHASE_5_EXECUTION_REPORT.md`](../test_plans/PHASE_5_EXECUTION_REPORT.md).
- Plano de teste em
  [`test_plans/PHASE_5_COMPUTER_CONTROL.md`](../test_plans/PHASE_5_COMPUTER_CONTROL.md).
- Defeito D-01 (TC-03) corrigido: `SafetyPolicy.resolve_path` recusa caminho
  relativo com `..`; teste em `tests/test_automation_safety.py`.
- Lacunas G-01 a G-11 automatizadas (20 testes novos nos arquivos existentes).
- Pendências registradas (não bloqueiam a fase): revisar o `.env` local, que
  está com `JARVIS_AUTOMATION_ENABLED=true` e `JARVIS_AUTOMATION_INPUT_ENABLED=true`;
  repetir TC-67 com `feche o notepad` em sessão sem janela do Bloco de Notas
  aberta (opcional).

---

# Concluído

- Comando único de desenvolvimento - Concluído em 17/12/2026 (item 5 das pendências): `python scripts/start_dev.py` sobe a API (127.0.0.1:8001) e o frontend (127.0.0.1:8080) juntos; Ctrl+C encerra os dois; testes em `tests/test_start_dev.py`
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
- Interrupção por voz - Concluída em 16/12/2026 (item 3 das pendências)
- Command Queue - Concluída em 16/12/2026 (item 4 das pendências): fila FIFO limitada em `VoiceConversation.submit_command()`, worker único, recusa com erro quando cheia, stop limpa pendências e erro em um comando não para a fila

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

### Concluído (itens das pendências)

- Captura de janela específica - Concluída em 17/12/2026 (item 6 das pendências) e simplificada no mesmo dia: o botão CAPTURAR TELA usa o seletor nativo do navegador (`getDisplayMedia`), que já permite escolher tela, janela ou aba, e abre o editor de captura (recorte com oito alças, caneta, seta, retângulo, desfoque por pixelização, texto, desfazer/refazer, remover última, copiar imagem, baixar PNG e concluir); a imagem final fica pendente para o próximo turno de `/api/chat`; a lista de janelas do backend (`GET /api/vision/windows`, `window_id` em `POST /api/vision/capture`) e os controles JANELAS, seletor de janelas e CAPTURAR JANELA foram removidos

- Captura de múltiplos monitores - Concluída em 18/12/2026 (item 7 das pendências): `ScreenCapture` lista monitores, captura todos combinados (índice 0) ou um monitor específico e recusa índice inválido; `GET /api/vision/monitors` devolve monitores e área combinada; `POST /api/vision/capture` aceita `monitor: 0` (todos) ou 1..N; botão 🖥 MONITORES na interface abre o seletor e manda a captura para o editor

### Concluído (itens das pendências)

- Tesseract como alternativa de OCR - Concluído em 20/12/2026 (item 8 das pendências): `TesseractProcessor` em `jarvis/vision/ocr.py` usa `pytesseract` e devolve `OCRResult` igual ao EasyOCR; agrupa palavras em linhas com confiança média; localiza o executável no PATH, em `JARVIS_TESSERACT_CMD` ou nos caminhos padrão do Windows; devolve `OCRProcessingError` claro quando o pacote ou o programa falta; testes em `tests/test_vision_ocr.py`

- Leitura de documentos - Concluída em 20/12/2026 (item 9 das pendências): `DocumentReader` em `jarvis/vision/document_reader.py` lê PDF (`pypdf`), DOCX (`python-docx` com parágrafos e tabelas) e texto (TXT, MD, CSV, JSON, LOG, XML, com fallback cp1252); `/api/chat` aceita `document` em base64 e `document_name`, extrai o texto, limita a 5 MiB e 10.000 caracteres e o envia ao modelo; botão 📄 DOCUMENTO na interface; testes em `tests/test_vision_documents.py`

### Pendente

- Nenhuma pendência da Fase 4 em aberto

### Pending from Phase 3

- Busca vetorial (ChromaDB) - Concluída na Phase 0.5

---

# Próximo passo

Avaliar a abertura da PHASE 6 do ROADMAP.md em documento próprio.
Resolver as pendências de validação: execução remota do CI, instalação em venv
limpo e teste manual com microfone real.
Revisar o `.env` local: a automação está ligada por padrão em desenvolvimento.
