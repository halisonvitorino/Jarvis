# PHASE 5 - COMPUTER CONTROL

Plano da fase que permite ao JARVIS agir no computador. A implementação
começa com as capacidades de menor risco. Cada incremento tem testes e rotas
próprias. O sistema continua funcional quando uma capacidade falha.

## Objetivo

Permitir que o JARVIS abra programas, manipule arquivos, use mouse e teclado,
controle janelas e abra sites. Toda ação segue a política de segurança.

## Módulos

| Módulo | Responsabilidade |
| --- | --- |
| `jarvis/automation/safety.py` | Habilitação, pastas permitidas, programas permitidos, confirmação e log |
| `jarvis/automation/processes.py` | Abrir, fechar e listar programas |
| `jarvis/automation/files.py` | Criar, mover, renomear e excluir arquivos |
| `jarvis/automation/input_control.py` | Mouse, teclado e atalhos |
| `jarvis/automation/windows.py` | Listar, focar e mover janelas |
| `jarvis/automation/browser.py` | Abrir sites e baixar arquivos |
| `jarvis/automation/chat.py` | Comandos de automação em linguagem natural no chat |
| `jarvis/ui/routes_automation.py` | Rotas HTTP em `/api/automation` |

## Configuração

| Variável | Padrão | Uso |
| --- | --- | --- |
| `JARVIS_AUTOMATION_ENABLED` | `false` | Liga a automação |
| `JARVIS_AUTOMATION_INPUT_ENABLED` | `false` | Liga mouse e teclado |
| `JARVIS_AUTOMATION_REQUIRE_CONFIRMATION` | `true` | Exige confirmação em ação destrutiva |
| `JARVIS_AUTOMATION_ALLOWED_DIRS` | `data/automation` | Pastas permitidas, separadas por vírgula |
| `JARVIS_AUTOMATION_ALLOWED_PROGRAMS` | `notepad,calc,mspaint` | Programas permitidos, separados por vírgula |
| `JARVIS_AUTOMATION_MAX_DOWNLOAD_BYTES` | `10485760` | Limite de cada download |

## Segurança

- A automação fica desligada por padrão.
- Toda ação passa por `SafetyPolicy`.
- Arquivos ficam restritos às pastas permitidas. Caminhos com `..` e caminhos
  fora da lista são recusados.
- Caminho relativo aceita as duas formas: `arquivo.txt` e
  `data/automation/arquivo.txt`. As duas gravam direto em `data/automation`,
  sem duplicar a pasta. Caminho absoluto também vale quando fica na pasta
  permitida.
- Programas precisam estar na lista permitida e o pedido traz só o nome. Um
  pedido com caminho é recusado, então o `PATH` decide o binário.
- Exclusão de arquivo, sobrescrita de arquivo e fechamento de processo exigem
  confirmação.
- O JARVIS não fecha o próprio processo, o processo que o iniciou nem os PIDs
  do núcleo do Windows.
- Mouse e teclado exigem uma chave separada. Clique e movimento exigem `x` e
  `y`; sem eles, nada acontece.
- Download aceita apenas `http` e `https`, recusa host local ou privado, grava
  em pasta permitida, não sobrescreve arquivo e respeita o limite de bytes.
- Cada ação grava um evento em `system_events` e uma linha no log.
- Se o pacote opcional `pyautogui` faltar, a rota devolve 503. O resto do
  sistema continua funcional.

## Rotas

| Método | Rota | Ação |
| --- | --- | --- |
| GET | `/api/automation/status` | Estado e limites |
| GET | `/api/automation/processes` | Lista processos |
| POST | `/api/automation/processes/open` | Abre programa permitido |
| POST | `/api/automation/processes/close` | Fecha processo com confirmação |
| POST | `/api/automation/files` | Cria, move, renomeia, exclui ou lista |
| GET | `/api/automation/windows` | Lista janelas |
| POST | `/api/automation/windows` | Foca ou move janela |
| POST | `/api/automation/input` | Move, clica, digita, atalho ou rolagem |
| POST | `/api/automation/browser` | Abre site ou baixa arquivo |

## Comandos pelo chat

O cérebro chama `AutomationCommands.handle` antes do provedor de IA. Se a
mensagem é um comando conhecido, a ação roda pela mesma `SafetyPolicy` e a
resposta é curta. Se não é comando, a conversa segue normal.

| Exemplo | Ação |
| --- | --- |
| `abra o notepad` | Abre um programa permitido |
| `abra a calculadora` | Abre um apelido em português (`calc`) |
| `feche o notepad` | Pede confirmação e fecha o processo |
| `liste os arquivos` | Lista a pasta permitida |
| `liste os arquivos em sub` | Lista uma pasta dentro da pasta permitida |
| `crie o arquivo nota.txt com conteudo oi` | Cria o arquivo |
| `apague o arquivo nota.txt` | Pede confirmação e apaga |
| `liste os processos` / `liste as janelas` | Consultas |
| `foque a janela calculadora` | Foca a janela pelo título |
| `abra o site https://example.com` | Abre o navegador |
| `baixe https://example.com/a.txt como a.txt` | Baixa para a pasta permitida |
| `mova o mouse para 100 200` / `clique em 100 200` | Mouse |
| `digite ola` / `atalho ctrl c` / `role -5` | Teclado e rolagem |

Apelidos em português apontam para o executável da lista: `calculadora` →
`calc`, `bloco de notas` → `notepad`, `paint` → `mspaint`, `explorador` →
`explorer`, `gerenciador de tarefas` → `taskmgr`, `word` → `winword` e assim
por diante. O apelido só funciona quando o executável está na lista permitida.
Para abrir outros programas, some o nome do executável em
`JARVIS_AUTOMATION_ALLOWED_PROGRAMS`.

Ação destrutiva não roda direto: o JARVIS descreve a ação e espera `sim`. Uma
outra mensagem descarta a pendência. Com
`JARVIS_AUTOMATION_REQUIRE_CONFIRMATION=false`, a ação roda na hora.

## Riscos

- Uma ação errada pode fechar um processo ou apagar um arquivo.
- O foco de janela pode mudar durante a execução.
- O `ctypes` e o `pyautogui` dependem da sessão gráfica do Windows.
- Um download pode trazer conteúdo indesejado.

Mitigação: confirmação, lista de programas, pastas permitidas, limite de bytes
e log de cada ação.

## Critérios de aceite

- [x] A automação desligada devolve 403 em todas as rotas de ação.
- [x] Ação destrutiva sem confirmação devolve 400.
- [x] Caminho fora das pastas permitidas devolve 422.
- [x] Programa fora da lista devolve 422.
- [x] Cada módulo tem teste pytest.
- [x] Cada ação grava evento em `system_events` e no log.
- [x] A suíte existente continua verde.
- [x] O servidor encerra com `should_exit` em teste automático.
- [ ] Preencher formulários no navegador (incremento futuro).
- [ ] Teste manual em sessão gráfica real do Windows.

## Ordem de implementação

1. Configuração e segurança.
2. Programas.
3. Arquivos.
4. Mouse, teclado e atalhos.
5. Janelas.
6. Navegador.
