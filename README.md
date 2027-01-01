# J.A.R.V.I.S

Just A Rather Very Intelligent System - assistente pessoal local para Windows.

Estado atual: **voz e visão básicas integradas**. A interface de chat, a API, as sessões, o roteamento e o cliente IA estão implementados. O microfone do navegador envia áudio ao servidor. O servidor transcreve a fala e devolve o texto. A fala da resposta é sintetizada no servidor e reproduzida no navegador. A captura de tela exige confirmação. A visão multimodal funciona nos provedores que aceitam imagem. A captura de tela é pedida pela própria interface, com confirmação, e a Wake Word pode ser ligada por configuração e alternada na interface. O controle do computador (Fase 5) está implementado e validado manualmente no Windows. A Fase 6 (Web Intelligence) está concluída com busca na web, data/hora, leitura de páginas, pesquisa aprofundada em várias fontes, comparação de fontes, descobertas na memória e atualização da base de conhecimento; essas capacidades ficam ligadas por padrão. A Fase 2 (Memory System) também está concluída, com preferências pessoais e base de conhecimento de projetos, documentos, rotinas e conhecimentos aprendidos. Os agentes (Fase 9) não estão implementados. Veja [ROADMAP.md](ROADMAP.md) e [TASKS.md](TASKS.md).

## Requisitos

- Windows 10/11
- Python 3.12+
- Git

## Instalação

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev,voice,vision]"
Copy-Item .env.example .env
```

Em Linux/CI, as mesmas dependências vêm de `requirements-dev.txt`:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

`pyproject.toml` é a fonte única das dependências (inclui `chromadb` e
`sentence-transformers`); `requirements*.txt` são espelhos para `pip -r`.

Os extras `voice` e `vision` são opcionais. A aplicação inicia sem eles.
Sem os extras, o microfone e a captura de tela respondem com um erro claro.
O arquivo `requirements.txt` lista o ambiente completo de desenvolvimento.

## Execução

```powershell
python -m uvicorn jarvis.ui.api:app --host 127.0.0.1 --port 8000
```

As sessões e mensagens são persistidas em SQLite (`JARVIS_DATABASE_PATH`, padrão `data/jarvis.db`) e continuam disponíveis depois de reiniciar o serviço. Cada execução cria até 50 sessões novas e mantém até 50 no cache de RAM; o excedente continua consultável no banco sob demanda. O modelo recebe até 20 mensagens recentes como contexto. O corpo de cada solicitação tem limite de 8 MiB (cobre uma imagem de 5 MiB em base64), e a resposta do Ollama tem limite de 2048 tokens e 1 MiB.

Se uma resposta não chegar, o texto permanece no campo. A interface reutiliza o identificador do envio ao tentar de novo, para não duplicar um turno já processado na mesma sessão. A API mantém os 1.000 identificadores concluídos mais recentes na memória; chaves mais antigas podem ser processadas novamente. Novas respostas também são anunciadas a leitores de tela.

## Frontend (TanStack Start)

Os fontes ficam em `jarvis/ui/tanstack/` e são versionados no repositório
principal (`node_modules`, `dist/`, `.output/`, `.tanstack/` e `.wrangler/`
continuam ignorados). Um clone limpo consegue buildar com:

```bash
cd jarvis/ui/tanstack
npm ci
npm run build
```

O build gera `.output/` (cliente em `.output/public/`, servidor Nitro). A API
serve o painel a partir de `jarvis/ui/static/` (que também está versionado):
após o build, copie os assets de `.output/public/` para `jarvis/ui/static/`.
Em desenvolvimento, use um comando só a partir da raiz do projeto:

```bash
python scripts/start_dev.py
```

Ele sobe a API em `127.0.0.1:8001` e o frontend em `127.0.0.1:8080`.
O frontend lê `jarvis/ui/tanstack/.env.development` (versionado), que já
aponta para a API — nenhum ajuste de URL é necessário. Pare com Ctrl+C.

As URLs do backend vêm de variáveis de build (nunca literais no código).
Em desenvolvimento, `.env.development` define os valores de 8001:

| Variável          | Padrão                        | Uso                                 |
| ----------------- | ----------------------------- | ----------------------------------- |
| `VITE_JARVIS_API` | `window.location.origin`      | base das chamadas HTTP (`/api/...`) |
| `VITE_JARVIS_WS`  | derivada de `VITE_JARVIS_API` | URL do `/ws/chat`                   |
| `VITE_JARVIS_AVATAR` | ligado                     | `0` volta ao orb atual (avatar expressivo é o padrão) |

A API libera CORS e `connect-src` do CSP apenas para origens de loopback
(`localhost` / `127.0.0.1`, qualquer porta), e o protocolo WebSocket é
versionado — veja [docs/protocolo-ws.md](docs/protocolo-ws.md).

## Testes

```powershell
pytest                                  # backend
cd jarvis/ui/tanstack
npx tsc --noEmit; npx vitest run        # frontend
cd ../..
npx playwright test                     # E2E (sobe o servidor de teste)
```

A suíte atual executa **668 casos** de backend (`pytest -q`, revalidado em 30/12/2026), **78 casos** de frontend (`vitest run`, 9 arquivos) e **76 casos** E2E em 8 specs (`npx playwright test --list` em 26/12/2026). O
workflow `.github/workflows/tests.yml` roda backend, frontend e E2E em jobs
separados e publica a contagem coletada/aprovada/falha/ignorada de cada
execução. Os testes não exigem `.env`, chaves nem rede: em `dev` a aplicação
inicia sem chave e o provedor sem chave é apenas ignorado.

## Configuração

Todas as variáveis usam o prefixo `JARVIS_` e podem vir do ambiente ou do arquivo `.env` (variáveis de ambiente têm prioridade). Caminhos relativos são resolvidos a partir da raiz do projeto.

| Variável                                 | Padrão                                                        | Descrição                                                           |
| ---------------------------------------- | ------------------------------------------------------------- | ------------------------------------------------------------------- |
| `JARVIS_APP_NAME`                        | `JARVIS`                                                      | Nome exibido nos logs                                               |
| `JARVIS_ENVIRONMENT`                     | `dev`                                                         | `dev` ou `prod`                                                     |
| `JARVIS_LOG_LEVEL`                       | `INFO`                                                        | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`                     |
| `JARVIS_LOG_DIR`                         | `logs`                                                        | Diretório dos logs                                                  |
| `JARVIS_LOG_MAX_BYTES`                   | `5242880`                                                     | Tamanho máximo do arquivo antes da rotação                          |
| `JARVIS_LOG_BACKUP_COUNT`                | `5`                                                           | Quantidade de arquivos rotacionados mantidos                        |
| `JARVIS_DATA_DIR`                        | `data`                                                        | Diretório de dados                                                  |
| `JARVIS_DATABASE_PATH`                   | `data/jarvis.db`                                              | Arquivo SQLite                                                      |
| `JARVIS_STT_MODEL_SIZE`                  | `base`                                                        | Tamanho do modelo de fala (Whisper)                                 |
| `JARVIS_STT_LANGUAGE`                    | `pt`                                                          | Idioma da fala.                                                     |
| `JARVIS_STT_TIMEOUT`                     | `30`                                                          | Prazo de uma transcrição, em segundos                               |
| `JARVIS_STT_WARMUP`                      | `true`                                                        | Pré-carrega o Whisper na subida do servidor (falha não derruba o app) |
| `JARVIS_STT_BEAM_SIZE`                   | `5`                                                           | Largura de busca do Whisper (1 é mais rápido em comandos curtos)    |
| `JARVIS_STT_CPU_THREADS`                 | `0`                                                           | Threads de CPU do Whisper (0 = padrão da biblioteca)                |
| `JARVIS_VOICE_LATENCY_LOG`               | `false`                                                       | Loga a latência de cada turno de voz (`[VOICE-LATENCY]`)            |
| `JARVIS_TTS_MAX_CHARACTERS`              | `2000`                                                        | Limite do texto da fala                                             |
| `JARVIS_TTS_STREAMING`                   | `true`                                                        | Sintetiza e envia a fala por frases enquanto o LLM ainda gera      |
| `JARVIS_VOICE_MAX_TOKENS`                | `512`                                                         | Teto de tokens do LLM no turno de voz                              |
| `JARVIS_VOICE_PROVIDER`                  | vazio                                                         | Provedor preferido no modo voz (fallback: ordem normal)            |
| `JARVIS_VOICE_FILLER_ENABLED`            | `true`                                                        | Toca uma frase curta de espera se o primeiro delta demorar        |
| `JARVIS_VOICE_FILLER_DELAY_MS`           | `900`                                                         | Prazo sem primeiro delta para tocar a frase de espera              |
| `JARVIS_TTS_CACHE`                       | `true`                                                        | Cacheia a síntese só de frases fixas do sistema                    |
| `JARVIS_VOICE_VAD`                       | `false`                                                       | Encerra a fala no servidor por Silero VAD (exige validar no microfone)| 
| `JARVIS_VOICE_VAD_THRESHOLD`             | `0.5`                                                         | Probabilidade mínima de fala no Silero VAD                         |
| `JARVIS_VOICE_VAD_SILENCE_MS`            | `600`                                                         | Silêncio contínuo (600–800 ms) que encerra a fala pelo VAD          |
| `JARVIS_VOICE_VAD_MIN_SPEECH_MS`         | `200`                                                         | Fala mínima antes de aceitar o endpoint do VAD                      |
| `JARVIS_VOICE_VAD_DEBUG`                 | `false`                                                       | Loga `[VAD-DEBUG]` por bloco (probabilidade e silêncio)             |
| `JARVIS_CAPTURE_ENABLED`                 | `true`                                                        | Permite a captura de tela                                           |
| `JARVIS_CHROMA_PATH`                     | `data/chroma`                                                 | Diretório do VectorStore (não versionado)                           |
| `JARVIS_MEMORY_DIR`                      | `data/memory`                                                 | Perfil de longo prazo                                               |
| `JARVIS_PROVIDER_ORDER`                  | `gemini,nvidia,omniroute,ollama`                              | Ordem de fallback (lista separada por vírgulas)                     |
| `JARVIS_REQUEST_TIMEOUT_SECONDS`         | `20`                                                          | Prazo de cada requisição a provedor                                 |
| `JARVIS_MEMORY_SEARCH_TIMEOUT_SECONDS`   | `10`                                                          | Prazo de uma busca vetorial                                         |
| `JARVIS_MEMORY_MIN_RELEVANCE`            | `1.5`                                                         | Distância máxima aceita na busca semântica                          |
| `JARVIS_MEMORY_MAX_RESULTS`              | `5`                                                           | Memórias recuperadas por turno                                      |
| `JARVIS_EMBEDDING_MODEL`                 | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | Modelo de embeddings (multilíngue)                                  |
| `JARVIS_KNOWLEDGE_ENABLED`               | `true`                                                        | Liga os comandos da base de conhecimento no chat (projetos, documentos, rotinas e conhecimentos) |
| `JARVIS_WAKE_WORD_ENABLED`               | `false`                                                       | Liga a escuta da Wake Word na inicialização                         |
| `JARVIS_WAKE_WORD_PHRASE`                | `jarvis`                                                      | Palavra de ativação                                                 |
| `JARVIS_WAKE_WORD_RMS`                   | `0.01`                                                        | RMS mínimo da janela para chamar o STT (descarta silêncio)           |
| `JARVIS_WAKE_WORD_DEBUG`                 | `false`                                                       | Loga RMS e transcrição de cada janela de escuta (diagnóstico)       |
| `JARVIS_WAKE_WORD_HITS`                  | `1`                                                           | Janelas com a palavra para ativar (1 = fala única ativa)             |
| `JARVIS_AUTOMATION_ENABLED`              | `false`                                                       | Liga as rotas de controle do computador                             |
| `JARVIS_AUTOMATION_INPUT_ENABLED`        | `false`                                                       | Liga mouse, teclado e atalhos                                       |
| `JARVIS_AUTOMATION_REQUIRE_CONFIRMATION` | `true`                                                        | Exige confirmação em ação destrutiva                                |
| `JARVIS_AUTOMATION_TOKEN`                 | vazio                                                         | Token local (>= 32 caracteres) exigido no header `X-JARVIS-Automation-Token` das rotas `/api/automation`; vazio responde `503 automation_token_not_configured` |
| `JARVIS_AUTOMATION_ALLOWED_DIRS`         | `data/automation`                                             | Pastas permitidas, separadas por vírgula                            |
| `JARVIS_AUTOMATION_ALLOWED_PROGRAMS`     | `notepad,calc,mspaint,explorer`                               | Programas permitidos (nome `.exe`/`.com` no Windows, sem argumentos; `.bat`/`.cmd` e scripts são recusados); `calculadora` e `bloco de notas` são apelidos |
| `JARVIS_WEB_SEARCH_ENABLED`              | `true`                                                        | Liga a busca na web do chat                                         |
| `JARVIS_WEB_SEARCH_BASE_URL`             | `https://lite.duckduckgo.com/lite/`                           | Endpoint da busca HTML (sem chave)                                  |
| `JARVIS_WEB_SEARCH_TIMEOUT_SECONDS`      | `10`                                                          | Prazo da busca na web, em segundos                                  |
| `JARVIS_WEB_SEARCH_MAX_RESULTS`          | `5`                                                           | Resultados usados por busca                                         |
| `JARVIS_WEB_READ_ENABLED`                | `true`                                                        | Lê o conteúdo das páginas públicas                                  |
| `JARVIS_WEB_READ_TIMEOUT_SECONDS`        | `8`                                                           | Prazo de cada download de página                                    |
| `JARVIS_WEB_READ_MAX_BYTES`              | `1048576`                                                     | Limite de bytes lidos de cada página                                |
| `JARVIS_WEB_READ_MAX_CHARS`              | `6000`                                                        | Limite de caracteres extraídos de cada página                       |
| `JARVIS_WEB_RESEARCH_ENABLED`            | `true`                                                        | Liga a pesquisa aprofundada em várias consultas e fontes           |
| `JARVIS_WEB_RESEARCH_MAX_QUERIES`        | `3`                                                           | Consultas derivadas por pergunta                                    |
| `JARVIS_WEB_RESEARCH_MAX_PAGES`          | `3`                                                           | Páginas lidas por pesquisa                                          |
| `JARVIS_WEB_MAX_TOTAL_CHARS`             | `12000`                                                       | Teto do texto de web no prompt                                      |
| `JARVIS_WEB_COMPARE_ENABLED`             | `true`                                                        | Liga o modo de comparação de fontes                                 |
| `JARVIS_WEB_SAVE_ENABLED`                | `true`                                                        | Permite salvar descobertas na memória pelo chat                     |
| `JARVIS_AUTOMATION_MAX_DOWNLOAD_BYTES`   | `10485760`                                                    | Limite de cada download                                             |

## Controle do computador

As rotas `/api/automation` abrem programas, pastas, manipulam arquivos, usam mouse e
teclado, controlam janelas, abrem sites e baixam arquivos. A automação fica
desligada por padrão. Ligue com `JARVIS_AUTOMATION_ENABLED=true` e configure
`JARVIS_AUTOMATION_TOKEN` com um valor aleatório local de pelo menos 32
caracteres; as rotas exigem o header `X-JARVIS-Automation-Token` e recusam
origem externa. Ações destrutivas usam confirmação emitida pelo servidor em
dois etapas (ver `docs/contrato-http.md`). No chat,
`abra o bloco de notas`, `abra a calculadora`, `abra a pasta downloads` e
`abra a pasta <nome>` usam a mesma política. Mouse e teclado exigem
também `JARVIS_AUTOMATION_INPUT_ENABLED=true`. O plano e a política de
segurança estão em [docs/PHASE_5_PLAN.md](docs/PHASE_5_PLAN.md). O pacote
opcional `pyautogui` vem no extra `automation`. A validação manual no Windows
está em [test_plans/PHASE_5_EXECUTION_REPORT.md](test_plans/PHASE_5_EXECUTION_REPORT.md):
59 casos executados em 16/12/2026, 58 aprovados (2 com ressalva) e nenhum
defeito aberto.

## Busca na web e data/hora

Perguntas de hora e data são respondidas pelo relógio local sem chamar o
modelo, e o prompt do sistema recebe a data e a hora atuais em toda conversa.
Pedidos explícitos (`pesquise ...`, `busque na internet ...`) e assuntos atuais
(jogos, notícias, cotações, previsão do tempo) disparam uma busca no DuckDuckGo
HTML, sem chave de API, e os resultados entram no contexto do modelo. Falha de
rede não derruba o turno. Desligue com `JARVIS_WEB_SEARCH_ENABLED=false`.
Com `JARVIS_WEB_RESEARCH_ENABLED=true`, pedidos de pesquisa aprofundada
(`pesquise a fundo ...`, `compare ...`, `pesquise em várias fontes ...`)
rodam até 3 consultas, juntam resultados sem repetir URL e limitam a 2 URLs
por domínio. As fontes saem numeradas (`[1]`, `[2]`, ...) e o prompt pede
citação pelos números. Com `JARVIS_WEB_READ_ENABLED=true`, o JARVIS lê o
conteúdo das páginas com `jarvis/integrations/page_reader.py`: valida o host
em cada redirecionamento, recusa host local ou privado, limita bytes e
caracteres e extrai o texto visível sem `script`, estilo ou navegação. Página
que falha é ignorada sem derrubar o turno. Com `JARVIS_WEB_COMPARE_ENABLED=true`,
o contexto agrupa as fontes e pede para apontar concordância e divergência com
citação. Com `JARVIS_WEB_SAVE_ENABLED=true`, `salve essa pesquisa` grava a
última resposta com consulta, resumo e URLs na memória e no índice vetorial.
`GET /api/web/status` mostra as flags e os limites. O plano está em
[docs/PHASE_6_PLAN.md](docs/PHASE_6_PLAN.md).

## Base de conhecimento e preferências

A base de conhecimento guarda projetos, documentos, rotinas e conhecimentos
aprendidos em `data/memory/knowledge_base.json` (via `KnowledgeBase` em
`jarvis/memory/knowledge_base.py`) e indexa cada entrada nova na busca
semântica (origem `knowledge`). No chat, comandos explícitos gravam sem
chamar o modelo: `lembre que meu projeto é X: ...`, `meu projeto é X`,
`guarde o documento X: ...`, `minha rotina é ...` e `aprenda que ...`.
`atualize a base de conhecimento` consolida as descobertas web salvas em
entradas `conhecimento`, sem duplicar. O resumo da base entra no prompt do
sistema e a busca semântica recupera entradas em sessões novas.
`GET /api/knowledge/status` mostra contagem e data; `POST /api/knowledge/refresh`
dispara a atualização. Desligue com `JARVIS_KNOWLEDGE_ENABLED=false`.
Preferências pessoais (`gosto de`, `prefiro`, `não gosto de`, `não prefiro`)
vão para o campo `preferencias` do perfil `default` e entram no prompt.

## Integrações externas (Fase 7)

A rodada 7.1 adiciona GitHub e Google Calendar **somente leitura** e
**desligados por padrão**. Com as flags `JARVIS_GITHUB_ENABLED=false` e
`JARVIS_GOOGLE_CALENDAR_ENABLED=false`, o chat e as rotas ficam iguais aos da
Fase 6. O JARVIS não cria issue, não comenta, não altera código, não faz push
e não cria, não edita nem apaga eventos.

No chat, pedidos explícitos usam o contexto externo: `minhas issues no github`,
`issues atribuídas a mim`,
`pull requests abertas em <owner>/<repo> no github`, `minha agenda`,
`agenda de hoje`, `próximos compromissos` e `o que tenho no calendário`. Com a
flag desligada, o chat responde fixo (`A integração com o GitHub está
desligada.` ou `A integração com o Google Calendar está desligada.`), com
modelo `external`, sem chamar o modelo. Sem credencial com a flag ligada, o
chat responde que a integração não está configurada. Falha de rede ou da API
não derruba o turno; o log guarda só o provedor e o tipo do erro.

Rotas: `GET /api/integrations/status`,
`GET /api/integrations/github/issues`,
`GET /api/integrations/github/repos/{owner}/{repo}/pulls` e
`GET /api/integrations/calendar/events`. Nenhuma rota devolve token, client
secret ou refresh token. O contrato está em
[docs/contrato-http.md](docs/contrato-http.md).

| Variável | Padrão | Uso |
| --- | --- | --- |
| `JARVIS_GITHUB_ENABLED` | `false` | Liga a integração com o GitHub |
| `JARVIS_GITHUB_TOKEN` | vazio | Token pessoal (fine-grained) com leitura de Issues, Pull requests e Metadata |
| `JARVIS_GITHUB_API_URL` | `https://api.github.com` | Base da API; só HTTPS e host permitido |
| `JARVIS_GOOGLE_CALENDAR_ENABLED` | `false` | Liga a integração com o Google Calendar |
| `JARVIS_GOOGLE_CLIENT_ID` | vazio | ID do cliente OAuth do Google |
| `JARVIS_GOOGLE_CLIENT_SECRET` | vazio | Segredo do cliente OAuth do Google |
| `JARVIS_GOOGLE_REFRESH_TOKEN` | vazio | Refresh token com escopo `calendar.readonly` |
| `JARVIS_GOOGLE_CALENDAR_ID` | `primary` | Agenda consultada (`primary` ou e-mail validado) |
| `JARVIS_EXTERNAL_TIMEOUT_SECONDS` | `10` | Prazo de cada chamada ao provedor |
| `JARVIS_EXTERNAL_MAX_ITEMS` | `5` | Máximo de itens por consulta e por bloco de contexto |
| `JARVIS_EXTERNAL_MAX_RESPONSE_BYTES` | `262144` | Limite de bytes de uma resposta de API |
| `JARVIS_EXTERNAL_MAX_OUTPUT_CHARS` | `4000` | Teto do bloco externo no prompt |

Para obter as credenciais fora do app: crie um fine-grained token no GitHub
com leitura de Issues, Pull requests e Metadata e coloque em
`JARVIS_GITHUB_TOKEN`. Para o Calendar, crie um cliente OAuth do tipo
"Desktop" no Google Cloud, ative a Calendar API e gere um refresh token com
escopo `https://www.googleapis.com/auth/calendar.readonly`; o app não abre tela
de consentimento nesta fase. O plano está em
[docs/PHASE_7_PLAN.md](docs/PHASE_7_PLAN.md) e o roteiro manual em
[test_plans/PHASE_7_EXTERNAL_INTEGRATIONS.md](test_plans/PHASE_7_EXTERNAL_INTEGRATIONS.md).

## Voz e visão

A voz usa `faster-whisper` para transcrever e `piper-tts` para sintetizar.
O navegador captura o microfone e envia blocos de 100 ms ao servidor.
Com `JARVIS_TTS_STREAMING=true` (padrão), o servidor fatia a resposta em frases e
envia `speech_audio` por WebSocket assim que cada frase fica pronta; o navegador
toca as frases em ordem. O `POST /api/voice/speak` continua como fallback e
caminho da resposta da Wake Word. `JARVIS_VOICE_LATENCY_LOG=true` loga a
latência de cada turno; `VITE_JARVIS_LATENCY_LOG=1` loga o TTFA no console.
O turno de voz usa um prompt de resposta curta e falável e o teto
`JARVIS_VOICE_MAX_TOKENS`; o turno de texto continua igual.
`JARVIS_STT_WARMUP=true` pré-carrega o Whisper na subida e
`CAPTURE_SILENCE_MS` (frontend) encerra a fala após 800 ms de silêncio.
O endpoint atual continua sendo o padrão. Com `JARVIS_VOICE_VAD=true`, o
servidor usa o Silero VAD (modelo que já vem no `faster-whisper`) sobre os
blocos recebidos, responde `endpoint` e o cliente fecha o microfone sem
enviar `audio_end`; se o VAD falhar, o `audio_end` do cliente ainda encerra.
A flag fica desligada até a validação no microfone real; a comparação está
em [docs/vad-avaliacao.md](docs/vad-avaliacao.md) e o script é
`scripts/evaluate_vad.py` (aceita `--recordings` com gravações reais).
O botão **CAPTURAR TELA** captura o monitor principal no servidor
(`POST /api/vision/capture`) e abre direto o editor, sem o seletor de
compartilhamento do navegador. O editor
permite recortar a área, fazer anotações (caneta, seta, retângulo, desfoque e
texto), copiar, baixar PNG ou concluir; a imagem final fica pendente e é
enviada no próximo turno de `/api/chat`. O botão **📄 DOCUMENTO** anexa PDF,
DOCX ou texto (TXT, MD, CSV, JSON, LOG, XML) de até 5 MiB ao próximo turno;
o servidor extrai até 10.000 caracteres e envia o texto ao modelo, sem gravar
o arquivo em disco.
O rodapé da barra lateral mostra o provedor e o modelo de IA ativos na sessão
(`GET /api/llm/status`).
A
**Wake Word** aparece na barra de controles e alterna por
`POST /api/voice/wake-word`. O detector do servidor é a única fonte da
palavra "Jarvis": o navegador envia janelas de pré-escuta a `/ws/voice` (só em
memória), o servidor descarta janelas silenciosas abaixo de
`JARVIS_WAKE_WORD_RMS` e compara a transcrição com a palavra inteira. Ao
detectar, o servidor envia o evento `wake`, a interface responde e abre a
captura do comando. Durante a fala do JARVIS a pré-escuta pausa, para a
própria voz não ativar a Wake Word, mas o detector continua ligado. O estado
`listening` segue o botão WAKE WORD (ligar/desligar). Só uma aba por vez é
dona da Wake Word; uma segunda recebe `wake_busy` e vê "A Wake Word já está em
uso em outra aba". `JARVIS_WAKE_WORD_ENABLED=true` faz a escuta do servidor
começar ligada na inicialização. Veja
[docs/protocolo-ws.md](docs/protocolo-ws.md) e
[docs/contrato-http.md](docs/contrato-http.md).
A variável de build `VITE_JARVIS_BROWSER_STT=1` liga a transcrição do
navegador como alternativa quando o servidor responde `stt_unavailable`.

## Estrutura

```text
jarvis/
├── core/          config.py, logger.py, errors.py, bootstrap.py
├── database/      connection.py, migrator.py, events.py, migrations/
├── brain/         ConversationManager, PromptBuilder, SessionManager, ModelRouter
├── memory/        (Phase 2)
├── voice/         (Phase 3)
├── vision/        (Phase 4)
├── automation/    (Phase 5)
├── integrations/  OllamaClient (Phase 1)
├── skills/        (Phase 8)
├── agents/        (Phase 9)
└── ui/            API FastAPI e interface web (Phase 1)
tests/             testes pytest
```

Ordem de inicialização (`jarvis/core/bootstrap.py`): configuração, logs, handler global de exceções, migrações do banco, registro do evento de startup.

## Banco de dados e migrações

As migrações ficam em `jarvis/database/migrations/` com o nome `NNNN_descricao.sql` (ex.: `0002_conversations.sql`). Cada uma roda em sua própria transação e é registrada em `schema_migrations`; migrações já aplicadas são ignoradas. Não use `BEGIN`/`COMMIT` dentro dos arquivos, o executor já delimita a transação.

## Logs

Os logs vão para o console e para `logs/jarvis.log` (rotativo). Em código, use:

```python
from jarvis.core.logger import get_logger

logger = get_logger("meu_modulo")  # -> "jarvis.meu_modulo"
```

Exceções não tratadas (inclusive em threads) são registradas como `CRITICAL` com traceback.
