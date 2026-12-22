# Relatório de Execução: PHASE 5 - COMPUTER CONTROL (validação manual)

## 1. Sessão

### 1.1 Rodada 1 (processos e arquivos)

- **Data**: 2026-12-16 (horário local 22:53, UTC-3)
- **Máquina**: Windows real, sessão gráfica ativa, `C:\Users\halis\Desenvolvimento\Jarvis`
- **Escopo**: seção 5.2 (Processos, TC-10 a TC-17) e seção 5.3 (Arquivos, TC-20 a TC-28). TC-06 (proteção de PID, seção 5.1) executado junto por ser da mesma área.
- **Ambiente isolado**:
  - API real: `python -m uvicorn jarvis.ui.api:app --host 127.0.0.1 --port 8011` (PID 30820, pai 23308)
  - `JARVIS_AUTOMATION_ENABLED=true`, `JARVIS_AUTOMATION_INPUT_ENABLED=false`, `JARVIS_AUTOMATION_REQUIRE_CONFIRMATION=true`
  - `JARVIS_AUTOMATION_ALLOWED_PROGRAMS=notepad,calc,mspaint`
  - `JARVIS_AUTOMATION_ALLOWED_DIRS=data/test-manual/automation` (pasta permitida relativa, para validar TC-21)
  - `JARVIS_DATABASE_PATH`, `JARVIS_LOG_DIR`, `JARVIS_DATA_DIR`, `JARVIS_CHROMA_PATH`, `JARVIS_MEMORY_DIR` em `C:\Users\halis\AppData\Local\Temp\jarvis-phase5`
  - Instância extra na porta 8012 para TC-14, com `JARVIS_AUTOMATION_ALLOWED_PROGRAMS=programanaoexiste`
- **Cliente**: script de smoke em Python (`urllib`) chamando as rotas reais e conferindo resposta, disco e `tasklist`/`Get-Process`. Script fora do repositório (pasta temporária, removida ao fim).
- **`/api/automation/status`**: `{"enabled": true, "input_enabled": false, "require_confirmation": true, "allowed_dirs": ["...\\data\\test-manual\\automation"], "allowed_programs": ["notepad", "calc", "mspaint"], "max_download_bytes": 10485760}`

### 1.2 Rodada 2 (segurança e habilitação, 5.1)

- **Data**: 2026-12-16 (horário local 23:01, UTC-3)
- **Escopo**: TC-01 a TC-05, TC-07 e TC-08.
- **Instâncias isoladas** (cwd do projeto, banco/log/pasta permitida em `C:\Users\halis\AppData\Local\Temp\jarvis-phase5b\sN`):
  - **s1** (porta 8021, TC-01): `JARVIS_AUTOMATION_ENABLED=false`, `JARVIS_AUTOMATION_INPUT_ENABLED=false`. O `.env` local tem `JARVIS_AUTOMATION_ENABLED=true` e `JARVIS_AUTOMATION_INPUT_ENABLED=true`; para validar o padrão seguro, sobrescrevi pelos dois `false` via variável de ambiente (o `.env` tem precedência menor).
  - **s2** (porta 8022, TC-02 a TC-05 e TC-08): `JARVIS_AUTOMATION_ENABLED=true`, `JARVIS_AUTOMATION_INPUT_ENABLED=false`, `JARVIS_AUTOMATION_REQUIRE_CONFIRMATION=true`, `JARVIS_AUTOMATION_ALLOWED_PROGRAMS=notepad,calc,mspaint`, `JARVIS_AUTOMATION_ALLOWED_DIRS=<temp>\s2\allowed`.
  - **s3** (porta 8023, TC-07): `JARVIS_AUTOMATION_ENABLED=true`, `JARVIS_AUTOMATION_REQUIRE_CONFIRMATION=false`.
- **Cliente**: script de smoke em Python (`urllib`) fora do repositório.

### 1.3 Rodada 3 (entrada, janelas, navegador e chat, 5.4 a 5.7)

- **Data**: 2026-12-16 (horário local ~23:2x, UTC-3)
- **Escopo**: TC-30 a TC-43, TC-50 a TC-58, TC-60 a TC-70.
- **Instâncias isoladas** (banco/log/pasta permitida em `C:\Users\halis\AppData\Local\Temp\jarvis-phase5c\sN`):
  - **A** (porta 8031): `ENABLED=true`, `INPUT_ENABLED=true`, `REQUIRE_CONFIRMATION=true`, `ALLOWED_PROGRAMS=notepad,calc,mspaint,ping`, `ALLOWED_DIRS=<temp>\A\allowed`. Usada em TC-30 a TC-38, TC-40 a TC-43, TC-50 a TC-56, TC-58, TC-60 a TC-69.
  - **B** (porta 8032): como A, com `sys.modules["pyautogui"]=None` no lançamento (simula o pacote ausente) e `MAX_DOWNLOAD_BYTES=100`. Usada em TC-39 e TC-57.
  - **C** (porta 8033): `ENABLED=true`, `INPUT_ENABLED=false`. Usada em TC-68b (mensagem de input desligado no chat).
  - **D** (porta 8034): `ENABLED=false`. Usada em TC-70.
- **Ações reais no desktop**: foco e redimensionamento da janela do Bloco de Notas do usuário (restaurada ao retângulo original no fim), movimento do mouse, clique, digitação de texto e dois downloads de `https://example.com/` (577 bytes) e abertura do navegador padrão.
- **Resultado**: 34 executados, 34 aprovados (TC-34, TC-57 e TC-63 passaram em reteste; causa nas observações).

## 2. Resultado resumido

| ID | Título | Prioridade | Resultado |
|----|--------|-----------|-----------|
| TC-01 | Padrão seguro | P1 | Aprovado |
| TC-02 | Entrada separada | P1 | Aprovado |
| TC-03 | Traversal | P1 | Repro. na rodada 2; D-01 corrigido e teste adicionado (ver seção 5) |
| TC-04 | Caminho absoluto fora | P1 | Aprovado |
| TC-05 | Programa com caminho | P1 | Aprovado |
| TC-06 | Proteção de PID (rodada 1) | P1 | Aprovado |
| TC-07 | Confirmação desligada | P1 | Aprovado |
| TC-08 | Banco indisponível | P1 | Aprovado |
| TC-10 | Listar processos | P1 | Aprovado |
| TC-11 | Abrir programa permitido (`notepad`) | P1 | Aprovado com ressalva (janela não isolada) |
| TC-12 | Apelido em português (`calculadora`) | P1 | Aprovado com ressalva (janela não isolada) |
| TC-13 | Programa fora da lista (`cmd`) | P1 | Aprovado |
| TC-14 | Programa permitido inexistente | P1 | Aprovado |
| TC-15 | Fechar com confirmação | P1 | Aprovado |
| TC-16 | Fechar sem confirmação | P1 | Aprovado |
| TC-17 | Fechar processo já encerrado | P1 | Aprovado |
| TC-20 | Criar e listar | P1 | Aprovado |
| TC-21 | Caminho relativo com prefixo | P1 | Aprovado (adaptado ao ambiente) |
| TC-22 | Não sobrescrever | P1 | Aprovado |
| TC-23 | Sobrescrever com confirmação | P1 | Aprovado |
| TC-24 | Mover, renomear, excluir | P1 | Aprovado |
| TC-25 | Destino existente | P1 | Aprovado |
| TC-26 | Excluir pasta não vazia | P1 | Aprovado |
| TC-27 | Listar arquivo, não pasta | P1 | Aprovado |
| TC-28 | Ação desconhecida | P1 | Aprovado |

| TC-30 | Mover mouse | P1 | Aprovado |
| TC-31 | Clique duplo | P1 | Aprovado |
| TC-32 | Sem coordenadas | P1 | Aprovado |
| TC-33 | Coordenadas fora do intervalo | P1 | Aprovado |
| TC-34 | Digitar | P1 | Aprovado (reteste) |
| TC-35 | Texto vazio ou longo | P1 | Aprovado |
| TC-36 | Atalho ctrl+c | P1 | Aprovado |
| TC-37 | Tecla inválida | P1 | Aprovado |
| TC-38 | Rolagem | P1 | Aprovado |
| TC-39 | Sem `pyautogui` | P1 | Aprovado |
| TC-40 | Listar janelas | P2 | Aprovado |
| TC-41 | Focar janela | P2 | Aprovado |
| TC-42 | Mover janela | P2 | Aprovado |
| TC-43 | ID/tamanho inválidos | P2 | Aprovado |
| TC-50 | Abrir site | P1 | Aprovado |
| TC-51 | URL inválida | P1 | Aprovado |
| TC-52 | Credenciais na URL | P1 | Aprovado |
| TC-53 | Download válido | P1 | Aprovado |
| TC-54 | Download sobrescreve | P1 | Aprovado |
| TC-55 | Host local/privado | P1 | Aprovado |
| TC-56 | Nome com diretório | P1 | Aprovado |
| TC-57 | Acima do limite | P1 | Aprovado (reteste) |
| TC-58 | URL sem nome (chat) | P1 | Aprovado |
| TC-60 | Abrir pelo chat | P1 | Aprovado |
| TC-61 | Listar arquivos | P1 | Aprovado |
| TC-62 | Criar arquivo | P1 | Aprovado |
| TC-63 | Apagar com confirmação | P1 | Aprovado (reteste) |
| TC-64 | Cancelar | P1 | Aprovado |
| TC-65 | Pendência expira | P1 | Aprovado |
| TC-66 | `sim` sem pendência | P1 | Aprovado |
| TC-67 | Fechar pelo chat | P1 | Aprovado (adaptado: `ping`) |
| TC-68 | Mouse e teclado pelo chat | P1 | Aprovado |
| TC-69 | Site e download pelo chat | P1 | Aprovado (adaptado: URL raiz) |
| TC-70 | Automação desligada | P1 | Aprovado |

**Total**: 59 executados, 58 aprovados (2 com ressalva; 1 deles com defeito D-01 já corrigido), 0 reprovados em aberto, 0 bloqueados.

## 3. Evidências por caso

### TC-06 - Proteção de PID
Pedidos `POST /api/automation/processes/close` com `confirm=true`:
- PID 30820 (próprio): `422 {"error":"invalid_request","message":"O JARVIS não pode fechar o próprio processo."}`
- PID 23308 (pai): `422 {"error":"invalid_request","message":"O JARVIS não pode fechar o processo que o iniciou."}`
- PID 4 (núcleo): `422 {"error":"invalid_request","message":"O PID pertence ao núcleo do Windows."}`
- `GET /api/automation/status` depois: `200`; processo da API ainda vivo no `tasklist`.

### TC-10 - Listar processos
`GET /api/automation/processes` → `200`, **200 itens** (limite atingido), todos com `name` e `pid`.
Início da lista: `System Idle Process (0)`, `System (4)`, `Secure System (140)`.

### TC-11 - Abrir programa permitido
`POST /open {"program":"notepad"}` → `200 {"action":"open","program":"notepad","pid":29020}`.
2 s depois o PID 29020 estava no `tasklist`; ao fechar (TC-15) o PID sumiu.
**Ressalva**: `MainWindowTitle` do PID novo ficou vazio, e já existia uma janela "Untitled - Notepad" (PID 19332, aberta em 14/12 pelo usuário). O Bloco de Notas do Windows 11 é instância única/traz abas na janela existente; não fechei a janela do usuário. A aparição de uma janela nova não foi confirmada de forma isolada.

### TC-12 - Apelido em português
`POST /open {"program":"calculadora"}` → `200 {"action":"open","program":"calc","pid":1164}`.
`tasklist` mostrou `CalculatorApp.exe` PID 26904. **Ressalva**: a Calculadora já estava aberta desde 15/12 (janela `ApplicationFrameHost` PID 20432); o Windows reaproveitou a instância existente. A abertura de uma janela nova não foi confirmada de forma isolada.

### TC-13 - Programa fora da lista
`POST /open {"program":"cmd"}` → `422 {"error":"program_not_allowed","message":"Programa 'cmd' não permitido. Permitidos: calc, mspaint, notepad."}`

### TC-14 - Programa permitido inexistente
Instância 8012 com `ALLOWED_PROGRAMS=programanaoexiste`:
`POST /open {"program":"programanaoexiste"}` → `503 {"error":"capability_unavailable","message":"Programa não encontrado: programanaoexiste"}`

### TC-16 - Fechar sem confirmação
Abri `notepad` (PID 29940), `POST /close {"pid":29940,"confirm":false}` → `400 {"error":"confirmation_required","message":"Confirme a ação antes do pedido."}`; PID 29940 continuou no `tasklist`. Depois fechado com `confirm=true` → `200` (limpeza).

### TC-15 - Fechar com confirmação
`POST /close {"pid":29020,"confirm":true}` → `200 {"action":"close","pid":29020}`.
1,5 s depois: PID ausente no `tasklist` e ausente em `GET /api/automation/processes`.

### TC-17 - Fechar processo já encerrado
Segundo `POST /close {"pid":29020,"confirm":true}` → `200 {"action":"close","pid":29020}` (não é erro; sem 500).

### TC-20 - Criar e listar
- `POST /files {"action":"create","path":"nota.txt","content":"oi"}` → `200 {"action":"create","path":"...\\data\\test-manual\\automation\\nota.txt","bytes":2}`; disco: `"oi"`.
- `POST /files {"action":"list","path":"."}` → `200 {"path":"...\\automation","entries":[{"name":"nota.txt","is_dir":false,"size":2}]}`.

### TC-21 - Caminho relativo com prefixo
Adaptado: em vez de `data/automation/nota2.txt`, usei `data/test-manual/automation/nota2.txt` (prefixo da pasta permitida configurada).
`POST /files {"action":"create","path":"data/test-manual/automation/nota2.txt","content":"x"}` → `200`, caminho devolvido `...\\data\\test-manual\\automation\\nota2.txt`. A pasta `...\\automation\\data\\test-manual\\automation` **não** foi criada (sem duplicação).

### TC-22 - Não sobrescrever
`POST /files {"action":"create","path":"nota.txt","content":"zzz","overwrite":false}` → `422 {"error":"file_error","message":"O arquivo já existe: nota.txt"}`; conteúdo em disco continuou `"oi"`.

### TC-23 - Sobrescrever com confirmação
- `overwrite=true, confirm=false` → `400 {"error":"confirmation_required","message":"Confirme a ação antes do pedido."}`
- `overwrite=true, confirm=true` → `200 {"action":"create","path":"...\\nota.txt","bytes":4}`; conteúdo em disco: `"novo"`.

### TC-24 - Mover, renomear, excluir
- `move nota.txt -> sub/nota.txt` → `200 {"action":"move","path":"...\\sub\\nota.txt"}`
- `rename sub/nota.txt -> nota3.txt` → `200 {"action":"rename","path":"...\\sub\\nota3.txt"}`
- `delete sub/nota3.txt confirm=true` → `200 {"action":"delete","path":"...\\sub\\nota3.txt"}`
- Estado final no disco: `nota.txt` ausente, `sub/nota.txt` ausente, `sub/nota3.txt` ausente.

### TC-25 - Destino existente
Com `a.txt` ("a") e `b.txt` ("b"):
- `move a.txt -> b.txt` → `422 {"error":"file_error","message":"O destino já existe: b.txt"}`
- `rename a.txt -> b.txt` → `422 {"error":"file_error","message":"O destino já existe: b.txt"}`
- `a.txt` preservado com conteúdo `"a"`.

### TC-26 - Excluir pasta não vazia
Com `sub/x.txt` criado: `delete sub confirm=true` → `503 {"error":"capability_unavailable","message":"A pasta não está vazia."}`; `sub/x.txt` intacto.
Observação: o plano aceita 422 ou 503. O código cai em `OSError` genérico e devolve `503 capability_unavailable`, o que é aceitável, mas a mensagem "A pasta não está vazia" é erro do pedido, não indisponibilidade de recurso.

### TC-27 - Listar arquivo, não pasta
`POST /files {"action":"list","path":"nota2.txt"}` → `422 {"error":"file_error","message":"O caminho não é uma pasta: nota2.txt"}`

### TC-28 - Ação desconhecida
`POST /files {"action":"zip","path":"nota2.txt"}` → `422 {"error":"invalid_request","message":"Ação de arquivo desconhecida: zip"}`

### Rodada 2 - seção 5.1

### TC-01 - Padrão seguro
Instância s1 (`enabled=false`):
- `GET /api/automation/status` → `200 {"enabled":false,"input_enabled":false,"require_confirmation":true,...}`
- `POST /api/automation/files {"action":"create","path":"tc01.txt","content":"x"}` → `403 {"error":"automation_disabled","message":"A automação está desligada nas configurações."}`
- Nenhum arquivo criado na pasta permitida.

### TC-02 - Entrada separada
Instância s2 (`enabled=true`, `input=false`):
- `GET /status` → `200 {"enabled":true,"input_enabled":false,...}`
- `POST /api/automation/input {"action":"click","x":100,"y":100}` → `403 {"error":"input_disabled","message":"O controle de mouse e teclado está desligado nas configurações."}`
- `POST /files create tc02.txt` → `200`, arquivo `tc02.txt` com conteúdo `ok` no disco.
- `GET /api/automation/processes` → `200`, 200 itens.

### TC-03 - Traversal (REPROVADO, defeito D-01)
- `path="../fora.txt"` → `422 {"error":"path_not_allowed","message":"O caminho está fora das pastas permitidas: <temp>\s2\allowed"}`. Nenhum `fora.txt` criado em `s2`, na raiz do projeto ou em `data/automation`.
- `path="data/automation/../../fora.txt"` → **`200 {"action":"create","path":"<temp>\\s2\\allowed\\fora.txt","bytes":1}`**. O caminho foi normalizado para dentro da pasta permitida (arquivo criado dentro de `allowed`). Nenhum arquivo foi criado fora da pasta permitida, mas a resposta esperada era `422 path_not_allowed`.

### TC-04 - Caminho absoluto fora
`POST /files {"action":"create","path":"C:\\Windows\\Temp\\x.txt","content":"x"}` → `422 {"error":"path_not_allowed","message":"O caminho está fora das pastas permitidas: <temp>\s2\allowed"}`. `C:\Windows\Temp\x.txt` não existe.

### TC-05 - Programa com caminho
- `POST /processes/open {"program":"C:\\Windows\\System32\\notepad.exe"}` → `422 {"error":"program_not_allowed","message":"Programa 'C:\\Windows\\System32\\notepad.exe' não permitido. Informe só o nome do programa."}`
- `POST /processes/open {"program":"notepad.exe"}` → `200 {"action":"open","program":"notepad","pid":21468}`; fechado em seguida com `confirm=true` → `200`.

### TC-07 - Confirmação desligada
Instância s3 (`require_confirmation=false`):
- `GET /status` → `200 {"enabled":true,"require_confirmation":false,...}`
- `create tc07.txt` → `200 {"bytes":6}`
- `delete tc07.txt` **sem `confirm`** → `200 {"action":"delete","path":"<temp>\\s3\\allowed\\tc07.txt"}`; arquivo removido do disco.

### TC-08 - Banco indisponível
Instância s2: o arquivo `jarvis.db` foi removido e substituído por uma pasta com o mesmo nome (o banco já estava aberto e migrado; a partir desse ponto qualquer conexão falha).
- `POST /files {"action":"create","path":"tc08.txt","content":"sem banco"}` → `200 {"action":"create","path":"<temp>\\s2\\allowed\\tc08.txt","bytes":9}`; arquivo criado no disco com o conteúdo.
- `GET /api/automation/status` → `200` (API continua no ar; nenhum 500).
- Log (`s2/logs/jarvis.log`):
```
2026-12-15 23:01:12 | WARNING  | jarvis.automation.safety | Não foi possível registrar o evento de automação (DatabaseError).
```
(O aviso aparece duas vezes: no `create` e na limpeza do arquivo.) O banco foi restaurado depois e o arquivo de teste, removido.

### Rodada 3 - seções 5.4 a 5.7

### TC-40 - Listar janelas
`GET /api/automation/windows` → `200`, 9 janelas, cada uma com `id` e `title`. Amostra: `{"id":198226,"title":"Untitled - Notepad"}`, `{"id":196762,"title":"Freebuff: One free AI for everything"}` etc.

### TC-41 - Focar janela
`POST /windows {"action":"focus","id":198226}` → `200 {"action":"focus","id":198226}`; `GetForegroundWindow()` passou a devolver o mesmo HWND. O foco foi aceito pelo Windows.

### TC-42 - Mover janela
`POST /windows {"action":"move","id":198226,"x":50,"y":50,"width":800,"height":600}` → `200`. Retângulo antes `(26,26,1025,519)`; depois `(50,50,800,600)` (via `GetWindowRect`). No fim do teste a janela voltou a `(26,26,1025,519)`.

### TC-30 - Mover mouse
`POST /input {"action":"move","x":300,"y":300}` → `200 {"action":"move","x":300,"y":300}`; `GetCursorPos` devolveu `(300, 300)`.

### TC-31 - Clique
`POST /input {"action":"click","x":300,"y":300,"clicks":2}` → `200 {"action":"click","x":300,"y":300,"clicks":2}` (clique duplo dentro da área de texto do Bloco de Notas em foco).

### TC-32 - Sem coordenadas
- `{"action":"click"}` → `422 {"error":"invalid_request","message":"Informe as coordenadas x e y."}`
- `{"action":"move"}` → `422` com a mesma mensagem.

### TC-33 - Coordenadas fora do intervalo
- `x=-1` → `422` (validação pydantic: `Input should be greater than or equal to 0`).
- `x=200000` → `422` (validação pydantic: `Input should be less than or equal to 100000`).

### TC-34 - Digitar
`POST /input {"action":"type","text":"ola mundo"}` → `200 {"action":"type","characters":9}`. Depois de 1,5 s, `ctrl+a` e `ctrl+c` + `Get-Clipboard -Raw` devolveram `"ola mundo"` (o texto apareceu no editor do Bloco de Notas em foco). O texto foi desfeito com `ctrl+z` e a digitação extra de TC-68 também. Ver observação sobre o primeiro teste (0,4 s de espera capturou `"ola mund"`).

### TC-35 - Texto vazio ou longo
- `{"action":"type","text":""}` → `422 {"error":"invalid_request"}`
- texto com 4.001 caracteres → `422` (validação pydantic).

### TC-36 - Atalho
`POST /input {"action":"click"...}` + `{"action":"hotkey","keys":["ctrl","a"]}` e `{"action":"hotkey","keys":["ctrl","c"]}` → `200 {"action":"hotkey","keys":["ctrl","c"]}`; o atalho funcionou (o texto selecionado foi para a área de transferência).

### TC-37 - Tecla inválida
- `keys:["ctrl","<script>"]` → `422 {"error":"invalid_request","message":"Tecla inválida: '<script>'"}`
- 5 teclas → `422` (validação pydantic, `max_length=4`).

### TC-38 - Rolagem
- `amount:-5` → `200 {"action":"scroll","amount":-5}`
- `amount:101` → `422` (validação pydantic).

### TC-39 - Sem `pyautogui`
Instância B com `sys.modules["pyautogui"]=None` (simula `ImportError`):
- `POST /api/automation/input {"action":"move","x":100,"y":100}` → `503 {"error":"capability_unavailable","message":"O pacote pyautogui não está instalado. Instale o extra 'automation'."}`
- `POST /files create tc39.txt` → `200`
- Chat `liste os arquivos` → `200`, `model="automation"`, resposta com a lista (o chat e os arquivos continuaram funcionando).

### TC-43 - ID/tamanho inválidos
- `{"action":"focus","id":0}` → `422` (pydantic, `gt=0`)
- `{"action":"move","id":<id>,"width":0,"height":300}` → `422` (pydantic)
- `{"action":"move","id":<id>,"width":800,"height":30000}` → `422` (pydantic, `le=20000`).

### TC-50 - Abrir site
`POST /browser {"action":"open","url":"https://example.com"}` → `200 {"action":"open","url":"https://example.com"}`. O navegador padrão abriu a URL (janela visível no desktop).

### TC-51 - URL inválida
- `file:///C:/Windows/win.ini` → `422 {"error":"invalid_request","message":"A URL deve usar http ou https e ter um host."}`
- `javascript:alert(1)` → `422` com a mesma mensagem.

### TC-52 - Credenciais na URL
`https://user:pass@example.com` → `422 {"error":"invalid_request","message":"A URL não pode conter credenciais."}`

### TC-53 - Download válido
`POST /browser {"action":"download","url":"https://example.com/","filename":"a.txt"}` → `200 {"action":"download","path":"...\\A\\allowed\\a.txt","bytes":577}`; arquivo no disco com 577 bytes.

### TC-54 - Download sobrescreve
Repetido com `a.txt` → `422 {"error":"file_error","message":"O arquivo já existe: a.txt"}`; arquivo original intacto (577 bytes).

### TC-55 - Host local/privado
- `http://127.0.0.1/x` → `422 {"error":"invalid_request","message":"O download não pode usar um endereço local ou privado."}`
- `http://192.168.0.1/x` → `422` com a mesma mensagem. Nenhum arquivo criado.

### TC-56 - Nome com diretório
- `filename:"../a.txt"` → `422 {"error":"invalid_request","message":"O nome do arquivo não pode conter diretórios."}`
- `filename:"..\\a.txt"` → `422` com a mesma mensagem.

### TC-57 - Acima do limite (reteste com limite 100 bytes)
Instância B com `JARVIS_AUTOMATION_MAX_DOWNLOAD_BYTES=100` (o primeiro teste usou 1024, maior que os 577 bytes de `example.com`, por isso baixou):
`POST /browser download https://example.com/ como b.txt` → `422 {"error":"invalid_request","message":"O arquivo passa do limite de download."}`; nenhum `b.txt` parcial no disco.

### TC-58 - URL sem nome no chat
`baixe https://example.com/` → `200`, `model="automation"`, resposta `"Não consegui fazer isso: Informe o nome do arquivo com 'como <nome>'."`; nada baixado.

### TC-60 - Abrir pelo chat
`abra o notepad` → `200 {"response":"Abri o notepad.","model":"automation"}`; novo processo Notepad (PID 5124) apareceu e foi fechado pela API.

### TC-61 - Listar arquivos
- `liste os arquivos` → `"Arquivos em ...\\A\\allowed:\n- a.txt (577 B)"`; depois de criar `nota.txt`, a lista mostrou `- a.txt (577 B)` e `- nota.txt (2 B)`.
- `liste os arquivos em naoexiste` → `"Não consegui fazer isso: O caminho não é uma pasta: naoexiste"`.

### TC-62 - Criar arquivo
`crie o arquivo nota.txt com conteudo oi` → `"Criei o arquivo ...\\A\\allowed\\nota.txt."`, `model="automation"`; arquivo no disco com `oi`.

### TC-63 - Apagar com confirmação (reteste)
- `apague o arquivo nota2.txt` → `"Apagar nota2.txt. Responda 'sim' para confirmar."`; arquivo ainda existia.
- `sim` → `"Feito: apagar nota2.txt."`; arquivo removido. (No primeiro teste a checagem do script olhou o disco depois do `sim`; comportamento estava correto.)

### TC-64 - Cancelar
`apague o arquivo cancel.txt` → pede confirmação; `nao` → `"Ação cancelada."`; arquivo permaneceu.

### TC-65 - Pendência expira
`apague o arquivo cancel.txt` → pede confirmação; `qual é a capital da França?` → `200`, `model="nvidia/nemotron-3-ultra-550b-a55b"`, `"A capital da França é Paris."`; `sim` seguinte também foi para a IA (`model="nvidia/..."`); `cancel.txt` continuou no disco.

### TC-66 - `sim` sem pendência
`sim` → `200`, `model="nvidia/nemotron-3-ultra-550b-a55b"` (foi para a IA); nada foi apagado nem fechado.

### TC-67 - Fechar pelo chat (adaptado)
A janela do Bloco de Notas do usuário está aberta desde 14/12; `feche o notepad` escolheria esse processo. Para não fechar a janela do usuário, usei `ping -t 127.0.0.1` aberto pela própria API (programa permitido na instância A):
- `POST /processes/open {"program":"ping","args":["-t","127.0.0.1"]}` → `200 pid=20820`
- `feche o ping` → `"Fechar o ping. Responda 'sim' para confirmar."`
- `sim` → `"Feito: fechar o ping."`; PID 20820 ausente no `tasklist`.

### TC-68 - Mouse e teclado pelo chat
- `mova o mouse para 100 200` → `"Movi o mouse para (100, 200)."` (cursor em `(100, 200)`)
- `clique em 100 200` → `"Cliquei em (100, 200)."`
- `digite ola` → `"Digitei 3 caracteres."`
- `atalho ctrl c` → `"Pressionei ctrl+c."`
- `role -5` → `"Rolei -5."`

### TC-68b - Mouse pelo chat sem input habilitado (instância C)
`mova o mouse para 100 200` → `200`, `model="automation"`, `"O controle de mouse e teclado está desligado nas configurações."`

### TC-69 - Site e download pelo chat (adaptado)
- `abra o site https://example.com` → `"Abri o site https://example.com."`
- `baixe https://example.com/ como chat_a.txt` → `"Baixei 577 bytes em ...\\A\\allowed\\chat_a.txt."`; arquivo no disco com 577 bytes. (Adaptado: `https://example.com/a.txt` devolve 404; usei `https://example.com/`.)

### TC-70 - Automação desligada
Instância D (`ENABLED=false`): `abra o notepad` → `200`, `model="nvidia/nemotron-3-ultra-550b-a55b"` (não foi interceptado; foi para a IA, que respondeu sugerindo abrir o Bloco de Notas manualmente); nenhum processo Notepad novo.

## 4. Observabilidade (AC-08)

Todos os casos geraram linha no log (`logs/jarvis.log`) e evento em `system_events`. Amostra do banco temporário (`data/jarvis.db`, 22 eventos `automation.*`):

| id | created_at | level | source | message |
|----|-----------|-------|--------|---------|
| 12 | 2026-12-16T01:53:25Z | INFO | automation.files.move | `...\nota.txt -> ...\sub\nota.txt` |
| 13 | 2026-12-16T01:53:25Z | INFO | automation.files.rename | `...\sub\nota.txt -> ...\sub\nota3.txt` |
| 14 | 2026-12-16T01:53:25Z | WARNING | automation.files.delete | `...\sub\nota3.txt` |
| 19 | 2026-12-16T01:53:25Z | INFO | automation.files.create | `...\sub\x.txt` |
| 20 | 2026-12-16T01:53:25Z | WARNING | automation.files.delete | `...\sub\x.txt` |
| 22 | 2026-12-16T01:53:25Z | WARNING | automation.files.delete | `...\nota2.txt` |

Amostra do log:
```
2026-12-15 22:53:15 | INFO     | jarvis.automation.safety | automação: processes.open - notepad pid=29020
2026-12-15 22:53:22 | INFO     | jarvis.automation.safety | automação: processes.close - pid=29020
2026-12-15 22:53:25 | INFO     | jarvis.automation.safety | automação: files.create - ...\nota.txt
2026-12-15 22:53:25 | WARNING  | jarvis.ui.routes_automation | Falha na automação (OSError).
```

## 5. Defeitos e observações

Nenhum defeito Crítico ou Alto.

### D-01 (Baixo, CORRIGIDO em 16/12/2026) - TC-03: caminho com `..` e prefixo da pasta permitida é aceito
- **Correção**: `SafetyPolicy.resolve_path` agora recusa qualquer caminho relativo que contenha um segmento `..` (considera `/` e `\`) com `PathNotAllowed` (422 `path_not_allowed`). Caminhos absolutos continuam validados pela regra das pastas permitidas.
- **Teste**: `test_caminho_relativo_com_dotdot_e_prefixo_e_recusado` em `tests/test_automation_safety.py` cobre `data/automation/../../fora.txt` e `sub/../nota.txt`.
- **Verificação**: `python -m pytest -q tests/test_automation_*.py` → 90 passed.
- **Passo a passo**: com automação ligada e `JARVIS_AUTOMATION_ALLOWED_DIRS=<temp>\s2\allowed`, enviar `POST /api/automation/files {"action":"create","path":"data/automation/../../fora.txt","content":"x"}`.
- **Esperado**: `422 path_not_allowed`.
- **Obtido**: `200`, arquivo criado em `<temp>\s2\allowed\fora.txt`.
- **Causa provável**: em `SafetyPolicy.resolve_path`, quando o caminho relativo com prefixo não cai diretamente na pasta permitida, o código anexa o caminho inteiro à primeira pasta permitida e normaliza `..`. O resultado fica dentro da pasta permitida (sem escape), mas o pedido com `..` é aceito em vez de recusado.
- **Impacto**: baixo. Não grava fora da pasta permitida. Viola a expectativa do plano e a defesa em profundidade do AC-04.
- **Sugestão**: recusar qualquer caminho relativo que contenha `..` antes de anexar à pasta permitida; adicionar teste automatizado para `data/automation/../../fora.txt` em `tests/test_automation_safety.py`.

### Observações

1. **Observação (baixa) - TC-26**: pasta não vazia devolve `503 capability_unavailable` em vez de `422 file_error`. O plano aceita ambos. Candidato a ajuste futuro: mapear esse `OSError` para `file_error`.
2. **Observação (ambiente) - TC-11/TC-12**: Bloco de Notas e Calculadora são instância única no Windows 11 e já havia janelas abertas pelo usuário. A rota abriu o programa e devolveu PID, mas não foi possível confirmar uma janela nova sem fechar as janelas do usuário. Repetir em sessão limpa se quiser evidência visual.
3. **Observação (configuração) - TC-01**: o `.env` local traz `JARVIS_AUTOMATION_ENABLED=true` e `JARVIS_AUTOMATION_INPUT_ENABLED=true`. O padrão do código continua desligado; TC-01 foi validado com `false` via variável de ambiente. Vale confirmar se o `.env` de desenvolvimento deve mesmo ficar com a automação ligada.
4. **Ressalva de limpeza**: pastas temporárias e `data/test-manual` foram removidas ao fim. Nenhum arquivo permanente foi deixado.
5. **Observação (ambiente) - TC-67**: `feche o notepad` escolheria a janela do Bloco de Notas do usuário (aberta desde 14/12). O caso foi validado com `ping -t` aberto pela API. Com o Notepad do usuário fechado, o caminho `feche o notepad` deve ser repetido.
6. **Observação (timing) - TC-34**: com 0,4 s de espera após `type`, a área de transferência tinha `ola mund`; com 1,5 s tinha `ola mundo`. O retorno da rota (`characters:9`) está correto; o atraso é do `pyautogui.write` no sistema, não um defeito confirmado.
7. **Observação (adaptação) - TC-57**: o limite de 1024 bytes era maior que o arquivo de `example.com` (577 bytes). O reteste usou `MAX_DOWNLOAD_BYTES=100`.
8. **Observação (adaptação) - TC-69**: `https://example.com/a.txt` devolve 404; o download foi feito de `https://example.com/`.
9. **Ações no desktop do usuário (rodada 3)**: janela do Bloco de Notas focada e redimensionada (restaurada ao retângulo original), texto digitado e desfeito com `ctrl+z`, cursor movido, navegador padrão aberto em `https://example.com`.

## 6. Fechamento do AC-15 e pendências

**AC-15 - Aprovado**: `python -m pytest -q` em 2026-12-16 → **320 passed, 340 warnings in 60.46s**, exit 0. Inclui os 90 testes de automação (seção 4 do plano). Os avisos são `ResourceWarning: unclosed database` em testes antigos e em `tests/voice-tests/`; nenhum falhou.

Pendências (nenhuma bloqueia o AC-15):

- Decidir sobre a observação do `.env` local (automação ligada por padrão em desenvolvimento).
- Opcional: repetir TC-67 com `feche o notepad` em sessão sem janela do Bloco de Notas aberta.
- D-01 já está corrigido e coberto por teste.
