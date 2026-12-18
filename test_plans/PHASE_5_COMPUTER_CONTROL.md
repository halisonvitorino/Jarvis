# Test Plan: PHASE 5 - COMPUTER CONTROL

## 1. Visão Geral

**Projeto**: J.A.R.V.I.S - Just A Rather Very Intelligent System
**Fase**: 5 - Computer Control (`jarvis/automation/`, `jarvis/ui/routes_automation.py`)
**Data do plano**: 2026-12-16
**Papel**: Testador Sênior
**Estado**: primeira rodada implementada em 12/12/2026. Lacunas G-01 a G-11 automatizadas em 16/12/2026. Suíte automatizada verde (90 testes de automação). Validação manual da seção 5 executada em 16/12/2026; resultados e evidências em `test_plans/PHASE_5_EXECUTION_REPORT.md`. Defeito D-01 (TC-03) corrigido. AC-15 fechado em 16/12/2026: `python -m pytest -q` → 320 passed, exit 0.

O JARVIS abre programas, manipula arquivos, usa mouse e teclado, controla janelas e abre sites. Toda ação passa por `SafetyPolicy` e grava evento em `system_events` e no log. A automação fica desligada por padrão.

---

## 2. Escopo

### 2.1 Dentro do escopo
- Política de segurança: habilitação, pastas permitidas, programas permitidos, confirmação, log.
- Rotas HTTP `/api/automation/*` e seus códigos de erro estáveis.
- Processos: listar, abrir, fechar.
- Arquivos: criar, mover, renomear, excluir, listar.
- Entrada: mouse, clique, texto, atalho, rolagem.
- Janelas: listar, focar, mover.
- Navegador: abrir site, baixar arquivo.
- Comandos em linguagem natural no chat (`AutomationCommands`), inclusive fluxo de confirmação "sim"/"não".
- Regressão: o sistema continua funcional com automação desligada ou com `pyautogui` ausente.

### 2.2 Fora do escopo
- Preencher formulários no navegador (incremento futuro).
- Fases 6 a 11 (pesquisa web, integrações externas, skills, agentes).
- Teste de carga e desempenho.

---

## 3. Critérios de Aceite

| ID | Critério | Prioridade | Tipo | Cobertura |
|----|----------|-----------|------|-----------|
| AC-01 | Automação desligada devolve 403 (`automation_disabled`) em todas as rotas de ação; `/status` continua 200 | Crítica | Segurança | Automatizado |
| AC-02 | Mouse e teclado devolvem 403 (`input_disabled`) sem `JARVIS_AUTOMATION_INPUT_ENABLED=true` | Crítica | Segurança | Automatizado |
| AC-03 | Ação destrutiva sem confirmação devolve 400 (`confirmation_required`) | Crítica | Segurança | Automatizado |
| AC-04 | Caminho fora das pastas permitidas, com `..` ou vazio devolve 422 (`path_not_allowed`) | Crítica | Segurança | Automatizado |
| AC-05 | Programa fora da lista, com caminho ou vazio devolve 422 (`program_not_allowed`) | Crítica | Segurança | Automatizado |
| AC-06 | O JARVIS não fecha o próprio processo, o processo pai nem PIDs do núcleo do Windows | Crítica | Segurança | Parcial |
| AC-07 | Download só aceita http/https, recusa host local/privado, não sobrescreve, respeita o limite de bytes e remove arquivo parcial em falha | Crítica | Segurança | Parcial |
| AC-08 | Cada ação grava evento em `system_events` e linha no log; falha do banco não quebra a ação | Alta | Observabilidade | Automatizado |
| AC-09 | `pyautogui` ausente devolve 503 (`capability_unavailable`) e o resto do sistema continua funcional | Alta | Resiliência | Parcial |
| AC-10 | Comandos no chat executam a ação e respondem em português; texto comum segue para a IA | Alta | Funcional | Automatizado |
| AC-11 | Ação destrutiva pelo chat só roda após "sim"; "não" cancela; outra mensagem descarta a pendência | Alta | Funcional | Parcial |
| AC-12 | Com `JARVIS_AUTOMATION_REQUIRE_CONFIRMATION=false`, a ação destrutiva roda na hora | Média | Funcional | Parcial |
| AC-13 | Abrir, fechar, listar, mover e renomear arquivos funcionam dentro das pastas permitidas | Crítica | Funcional | Automatizado |
| AC-14 | Janelas listam, focam e movem com IDs e tamanhos válidos | Alta | Funcional | Automatizado (fake) |
| AC-15 | Os 90 testes de automação e a suíte completa continuam verdes | Crítica | Regressão | Automatizado |

---

## 4. Matriz da Suíte Automatizada Existente

Executar com `python -m pytest -q tests/test_automation_*.py`.

| Arquivo | Testes | Área |
|---------|--------|------|
| `tests/test_automation_safety.py` | 9 | Habilitação, confirmação, caminho, programa, log/evento |
| `tests/test_automation_aliases.py` | 3 | Apelidos em português (`calculadora` -> `calc`) |
| `tests/test_automation_processes.py` | 14 | `tasklist`/`ps`, abrir, fechar, proteção de PID (próprio, pai, núcleo) |
| `tests/test_automation_files.py` | 11 | Criar, mover, renomear, excluir, listar, sobrescrever |
| `tests/test_automation_input.py` | 9 | Mouse, teclado, atalho, dispatch, limites |
| `tests/test_automation_windows.py` | 4 | Listar, focar, mover com backend falso |
| `tests/test_automation_browser.py` | 12 | Abrir site, download, limite, host local/privado, credenciais, falha parcial |
| `tests/test_automation_routes.py` | 11 | Rotas HTTP e códigos de erro |
| `tests/test_automation_commands.py` | 17 | Comandos no chat, confirmação, expiração, streaming |

Observação: os arquivos `tests/voice-tests/test_automation_*.py` pertencem ao plano da Fase 3 (fluxos de voz), não a esta fase.

---

## 5. Casos de Teste Manuais e Complementares

Prioridade: P1 = bloqueia entrega, P2 = importante, P3 = desejável.

### 5.1 Segurança e habilitação (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-01 | Padrão seguro | Iniciar API com `.env` padrão. `GET /api/automation/status`. `POST /api/automation/files` com `action=create`. | `/status` mostra `enabled=false`; o POST devolve 403 `automation_disabled`. |
| TC-02 | Entrada separada | Ligar só `JARVIS_AUTOMATION_ENABLED=true`. `POST /api/automation/input` com `action=click`. | 403 `input_disabled`; arquivos e processos funcionam. |
| TC-03 | Traversal | Com automação ligada, criar arquivo em `../fora.txt` e em `data/automation/../../fora.txt`. | 422 `path_not_allowed`; nenhum arquivo é criado fora da pasta. |
| TC-04 | Caminho absoluto fora | Criar arquivo em `C:\Windows\Temp\x.txt`. | 422 `path_not_allowed`. |
| TC-05 | Programa com caminho | `POST /api/automation/processes/open` com `program="C:\\Windows\\System32\\notepad.exe"` e com `program="notepad.exe"` (permitido). | Primeiro: 422 `program_not_allowed`. Segundo: abre (ver TC-14). |
| TC-06 | Proteção de PID | Fechar o PID da própria API, o PID do shell que a iniciou e o PID 4. | Recusa (`invalid_request`/422); a API e o shell continuam vivos. |
| TC-07 | Confirmação desligada | `JARVIS_AUTOMATION_REQUIRE_CONFIRMATION=false`: `POST /api/automation/files` com `action=delete` sem `confirm`. | Exclui o arquivo e devolve 200. |
| TC-08 | Banco indisponível | Apontar `JARVIS_DATABASE_PATH` para caminho inválido e executar uma ação permitida. | A ação ocorre; log mostra aviso; nenhum erro 500. |

### 5.2 Processos (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-10 | Listar processos | `GET /api/automation/processes`. | 200 com lista de `{name, pid}`; limite 200. |
| TC-11 | Abrir programa permitido | `POST /api/automation/processes/open` com `program="notepad"`. | 200 com `pid`; janela do Bloco de Notas aparece. |
| TC-12 | Apelido em português | Abrir `program="calculadora"`. | 200 com `program="calc"`; Calculadora aparece. |
| TC-13 | Programa fora da lista | Abrir `program="cmd"`. | 422 `program_not_allowed` com a lista de permitidos. |
| TC-14 | Programa inexistente | Remover `mspaint` do `PATH` ou usar nome permitido ausente. | 503 `capability_unavailable`. |
| TC-15 | Fechar com confirmação | Abrir `notepad` (TC-11). `POST /api/automation/processes/close` com `{pid, confirm:true}`. | 200; processo some do `tasklist` e do `GET /processes`. |
| TC-16 | Fechar sem confirmação | Mesmo pedido com `confirm:false`. | 400 `confirmation_required`; processo continua aberto. |
| TC-17 | Fechar processo já encerrado | Fechar o mesmo PID duas vezes. | 200 (não é erro) ou ausência do PID tratada sem 500. |

### 5.3 Arquivos (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-20 | Criar e listar | `create` em `nota.txt` com `content="oi"`. `GET`/`POST` `action=list` em `.`. | 200; arquivo criado em `data/automation/nota.txt`; listagem mostra nome e tamanho. |
| TC-21 | Caminho relativo x com prefixo | Criar em `data/automation/nota2.txt`. | Não duplica a pasta (`data/automation/data/automation` não existe). |
| TC-22 | Não sobrescrever | Criar `nota.txt` de novo com `overwrite=false`. | 422 `file_error`; conteúdo antigo mantido. |
| TC-23 | Sobrescrever com confirmação | Criar `nota.txt` com `overwrite=true, confirm=false`; repetir com `confirm=true`. | Primeiro: 400 `confirmation_required`. Segundo: 200; conteúdo novo. |
| TC-24 | Mover, renomear, excluir | Mover `nota.txt` para `sub/nota.txt`; renomear para `nota3.txt`; excluir com `confirm=true`. | 200 em cada passo; estado final confere no disco. |
| TC-25 | Destino existente | Mover ou renomear para nome que já existe. | 422 `file_error`; origem preservada. |
| TC-26 | Excluir pasta não vazia | Criar `sub/x.txt` e tentar excluir `sub`. | 422/503 de erro de arquivo; pasta e conteúdo intactos. |
| TC-27 | Listar arquivo, não pasta | `action=list` em `nota.txt`. | 422 `file_error`. |
| TC-28 | Ação desconhecida | `action="zip"`. | 422 `invalid_request`. |

### 5.4 Entrada: mouse, teclado e atalhos (P1/P2)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-30 | Mover mouse | `POST /input` `{action:"move", x:300, y:300}`. | Cursor vai para (300, 300); 200. |
| TC-31 | Clique | `{action:"click", x:300, y:300, clicks:2}`. | Clique duplo no ponto; 200. |
| TC-32 | Sem coordenadas | `{action:"click"}` e `{action:"move"}`. | 422 `invalid_request`; nada acontece. |
| TC-33 | Coordenadas fora do intervalo | `x:-1` ou `x:200000`. | 422; nada acontece. |
| TC-34 | Digitar | `{action:"type", text:"ola mundo"}` com o Bloco de Notas em foco. | Texto aparece no editor; 200 com `characters:9`. |
| TC-35 | Texto vazio ou longo | `text:""` e texto com 4.001 caracteres. | 422; nada é digitado. |
| TC-36 | Atalho | `{action:"hotkey", keys:["ctrl","c"]}`. | Combinação executada; 200. |
| TC-37 | Tecla inválida | `keys:["ctrl","<script>"]` ou 5 teclas. | 422; nada é pressionado. |
| TC-38 | Rolagem | `{action:"scroll", amount:-5}` e `amount:101`. | 200 no primeiro; 422 no segundo. |
| TC-39 | Sem `pyautogui` | Desinstalar o extra `automation` (ou simular `ImportError`) e chamar `/input`. | 503 `capability_unavailable`; chat e arquivos continuam funcionando. |

### 5.5 Janelas (P2)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-40 | Listar janelas | `GET /api/automation/windows`. | 200 com janelas visíveis `{id, title}`; no máximo 200. |
| TC-41 | Focar janela | Abrir Bloco de Notas; focar a janela pelo `id`. | Janela vem para a frente; 200. Se o Windows recusar, 503 `capability_unavailable`. |
| TC-42 | Mover janela | `{action:"move", id, x:50, y:50, width:600, height:400}`. | Janela muda de posição e tamanho. |
| TC-43 | ID/tamanho inválidos | `id:0`, `width:0`, `height:30000`. | 422 `invalid_request`. |

### 5.6 Navegador (P1/P2)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-50 | Abrir site | `{action:"open", url:"https://example.com"}`. | Navegador padrão abre a URL; 200. |
| TC-51 | URL inválida | `url:"file:///C:/Windows/win.ini"` e `url:"javascript:alert(1)"`. | 422 `invalid_request`. |
| TC-52 | Credenciais na URL | `url:"https://user:pass@example.com"`. | 422 `invalid_request`. |
| TC-53 | Download válido | Baixar arquivo público pequeno com nome `a.txt`. | 200; arquivo em `data/automation/a.txt`; tamanho confere. |
| TC-54 | Download sobrescreve | Repetir TC-53 com o mesmo nome. | 422 `file_error`; arquivo original intacto. |
| TC-55 | Host local/privado | `url:"http://127.0.0.1/x"` e `url:"http://192.168.0.1/x"`. | 422 `invalid_request`; nenhuma conexão. |
| TC-56 | Nome com diretório | `filename:"../a.txt"` e `filename:"..\\a.txt"`. | 422 `invalid_request`. |
| TC-57 | Acima do limite | Baixar arquivo maior que `JARVIS_AUTOMATION_MAX_DOWNLOAD_BYTES`. | 422; nenhum arquivo parcial fica no disco. |
| TC-58 | URL sem nome | `baixe https://example.com/` no chat sem `como`. | Resposta pedindo `como <nome>`; nada é baixado. |

### 5.7 Comandos no chat (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-60 | Abrir pelo chat | Enviar `abra o notepad`. | Resposta "Abri o notepad."; provedor de IA não é chamado. |
| TC-61 | Listar arquivos | `liste os arquivos` e `liste os arquivos em sub`. | Lista formatada com tamanho; pasta inexistente devolve mensagem de erro curta. |
| TC-62 | Criar arquivo | `crie o arquivo nota.txt com conteudo oi`. | "Criei o arquivo ..."; arquivo criado. |
| TC-63 | Apagar com confirmação | `apague o arquivo nota.txt`; responder `sim`. | Primeiro: pede confirmação. Depois: "Feito: apagar nota.txt." |
| TC-64 | Cancelar | Repetir TC-63 e responder `nao`. | "Ação cancelada."; arquivo continua. |
| TC-65 | Pendência expira | Pedir apagar e enviar `qual é a capital da França?`. | Pendência descartada; mensagem segue para a IA; arquivo continua. |
| TC-66 | `sim` sem pendência | Enviar `sim` sem ação pendente. | Não apaga nem fecha nada; mensagem segue para a IA. |
| TC-67 | Fechar pelo chat | `feche o notepad`; confirmar com `sim`. | Processo fechado após confirmação. |
| TC-68 | Mouse e teclado pelo chat | `mova o mouse para 100 200`, `clique em 100 200`, `digite ola`, `atalho ctrl c`, `role -5`. | Respostas curtas; ações executadas; sem input habilitado, mensagem de erro clara. |
| TC-69 | Site e download pelo chat | `abra o site https://example.com`; `baixe https://example.com/a.txt como a.txt`. | Abre o site e baixa o arquivo; mensagens em português. |
| TC-70 | Automação desligada | Com `JARVIS_AUTOMATION_ENABLED=false`, enviar `abra o notepad`. | O comando não intercepta; a mensagem segue para a IA. |

---

## 6. Dados de Teste e Ambiente

- **Sistema**: Windows 10/11, sessão gráfica ativa, Python 3.12+, projeto instalado com `pip install -e ".[dev,voice,vision,automation]"` (ou copiar/instalar `pyautogui`).
- **Isolamento**: usar `JARVIS_DATABASE_PATH` e `JARVIS_AUTOMATION_ALLOWED_DIRS` apontando para pasta temporária (por exemplo `data/test-manual/automation`) e banco temporário. Não usar `data/jarvis.db` real.
- **Configuração de teste**: começar com `JARVIS_AUTOMATION_ENABLED=true`, `JARVIS_AUTOMATION_INPUT_ENABLED=true`, `JARVIS_AUTOMATION_REQUIRE_CONFIRMATION=true` e `JARVIS_AUTOMATION_ALLOWED_PROGRAMS=notepad,calc,mspaint`.
- **Dados**: arquivos de texto pequenos; um arquivo público pequeno para download; um arquivo local acima do limite (servido por servidor local de teste apenas para o teste do limite).
- **Automação**: script Python de smoke (por exemplo `scripts/` ou um arquivo temporário fora do repositório) que chama as rotas reais e compara o resultado.

---

## 7. Lacunas de Cobertura Encontradas (candidatas a teste automatizado)

Estes comportamentos existiam no código sem teste direto. **Todos foram automatizados em 16/12/2026**:

| ID | Lacuna | Arquivo | Estado |
|----|--------|---------|--------|
| G-01 | PID do processo pai e PID <= 4 recusados | `tests/test_automation_processes.py` | Coberto |
| G-02 | Sobrescrever arquivo exige confirmação e grava conteúdo novo | `tests/test_automation_files.py` | Coberto |
| G-03 | Mover/renomear para destino existente não perde a origem | `tests/test_automation_files.py` | Coberto |
| G-04 | Excluir pasta vazia funciona; listar arquivo (não pasta) dá erro | `tests/test_automation_files.py` | Coberto |
| G-05 | `type_text` vazio/4.001 caracteres e `scroll` fora de -100..100 | `tests/test_automation_input.py` | Coberto |
| G-06 | `clicks` inválido (0, 4) em `/input` | `tests/test_automation_input.py`, `tests/test_automation_routes.py` | Coberto |
| G-07 | URL com credenciais recusada; `javascript:`/`file:` recusados | `tests/test_automation_browser.py` | Coberto |
| G-08 | Falha no meio do download remove o arquivo parcial | `tests/test_automation_browser.py` | Coberto |
| G-09 | Rota `/input` devolve 503 com `ImportError` do `pyautogui` | `tests/test_automation_routes.py` | Coberto |
| G-10 | Chat: `sim` sem pendência, pendência expirada, `require_confirmation=false` | `tests/test_automation_commands.py` | Coberto |
| G-11 | Chat: `feche <programa>` sem processo encontrado devolve mensagem clara | `tests/test_automation_commands.py` | Coberto |

---

## 8. Entrada e Saída

**Entrada**: build atual (commit `4baea50` ou posterior), suíte existente verde, Windows com sessão gráfica, pasta permitida vazia.

**Saída**:
- 100% dos casos P1 executados e aprovados.
- Nenhum defeito Crítico ou Alto aberto.
- 90 testes de automação verdes e suíte completa verde (16/12/2026: 320 passed).
- Evidências registradas: respostas das rotas, trechos de log e eventos em `system_events`.

---

## 9. Riscos e Restrições

| Risco | Impacto | Mitigação |
|-------|---------|-----------|
| Teste manual move mouse, clica, digita ou abre janelas na máquina do usuário | Alto | Avisar o usuário antes; usar coordenadas de uma janela de teste (Bloco de Notas); evitar fechar processos fora dos abertos pelo teste. |
| `SetForegroundWindow` recusado pelo Windows | Médio | Aceitar 503 `capability_unavailable` como comportamento documentado; repetir a partir da janela da API em primeiro plano. |
| `pyautogui.FAILSAFE` dispara ao levar o mouse ao canto | Baixo | Manter o mouse longe de (0, 0) durante os testes. |
| Download depende de rede | Médio | Usar URL pública estável e pequena; registrar a data e o tamanho observado. |
| Teste de limite de download precisa de servidor maior que 10 MiB | Baixo | Usar `JARVIS_AUTOMATION_MAX_DOWNLOAD_BYTES=1024` e um arquivo público de poucos KB. |
| Diferença entre Windows real e backend falso dos testes | Médio | A seção 5 é a validação que a suíte automatizada não cobre. |

---

## 10. Entregáveis

- Este plano de teste.
- Relatório de execução com resultado por caso (Aprovado / Reprovado / Bloqueado / Não executado).
- Lista de defeitos com passo a passo de reprodução e evidência.
- Sugestão de novos testes automatizados para as lacunas G-01 a G-11.
