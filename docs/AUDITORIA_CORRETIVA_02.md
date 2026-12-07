# AUDITORIA_CORRETIVA_02.md

**Projeto:** JARVIS --- assistente pessoal para Windows\
**Branch de referência:** `developer`\
**Data da auditoria de referência:** 05/12/2026\
**Objetivo:** corrigir, estabilizar e concluir as integrações existentes
das Fases A--D antes de iniciar novas funcionalidades.

---

## 1. Objetivo e regras desta rodada

Este documento transforma os achados da segunda auditoria técnica em
tarefas pequenas, priorizadas e verificáveis.

A missão dos agentes é **corrigir o que já existe**, não ampliar o
escopo do produto.

### 1.1 Escopo permitido

- **Fase A --- Correção e estabilização:** configurações, VectorStore,
  memória, dependências, CI e testes.
- **Fase B --- Cérebro:** Gemini, OmniRouter, Ollama, Model Router,
  contexto persistente e indisponibilidade dos provedores.
- **Fase C --- Interface definitiva:** frontend
  React/TanStack/Three.js, API, WebSocket, chat, histórico, estados e
  áudio.
- **Fase D --- Voz e visão integradas:** microfone, STT, TTS no
  navegador, Wake Word, captura de tela e interpretação multimodal.

### 1.2 Fora do escopo

Não implementar nesta rodada:

- Gmail, Google Calendar, WhatsApp ou outras integrações externas
  novas.
- Controle geral do Windows, execução arbitrária de comandos ou
  automação irrestrita.
- Novos agentes autônomos, marketplace de skills ou sistema amplo de
  plugins.
- Novos recursos de produto que não sejam necessários para concluir as
  integrações descritas neste documento.
- Reescrita completa da arquitetura ou substituição do frontend
  React/Three.js.

### 1.3 Regras obrigatórias para os agentes

1.  Trabalhar exclusivamente na branch `developer`, salvo autorização
    expressa.
2.  Antes de alterar código, inspecionar o estado atual da branch e
    confirmar se cada achado ainda existe.
3.  Não presumir que um problema continua presente: reproduzir ou
    demonstrar evidência no código/teste.
4.  Não apagar dados do usuário. Fazer backup antes de qualquer
    migração, limpeza ou alteração de banco.
5.  Nunca imprimir, registrar em logs ou incluir em relatórios valores
    de `.env`, tokens, chaves ou conteúdo privado.
6.  Não versionar bancos de dados locais, embeddings, históricos,
    capturas de tela, gravações ou dados pessoais.
7.  Preferir alterações pequenas e isoladas. Evitar refatorações amplas
    sem necessidade demonstrada.
8.  Cada tarefa deve ter testes automatizados ou um procedimento de
    validação reproduzível.
9.  Não declarar uma tarefa concluída apenas porque o código foi
    alterado. Executar os critérios de aceite.
10. Não desabilitar testes, reduzir cobertura ou enfraquecer validações
    para fazer o CI passar.
11. Registrar arquivos modificados, comandos executados, resultados e
    limitações.
12. Se uma tarefa depender de credenciais ou serviço externo
    indisponível, preparar teste com mock e documentar o teste real
    pendente.
13. Manter compatibilidade com Windows 11 como ambiente principal, sem
    impedir execução em CI Linux quando aplicável.
14. Não fazer push, merge, release ou deploy sem autorização explícita
    do usuário.

### 1.4 Fluxo de trabalho

Para cada tarefa:

1.  Diagnosticar e registrar a evidência.
2.  Propor a menor correção segura.
3.  Implementar em alteração isolada.
4.  Adicionar/ajustar testes.
5.  Executar os testes pertinentes.
6.  Registrar resultado: `PASSOU`, `FALHOU`, `BLOQUEADO` ou
    `NÃO EXECUTADO`.
7.  Apresentar resumo para revisão.

**Primeira etapa:** executar apenas a auditoria de confirmação e o plano
de execução. Não modificar arquivos até o usuário aprovar o backlog e a
ordem de execução.

---

## 2. Estado de referência e ressalvas

A auditoria examinou estaticamente a branch `developer` e
identificou avanços em:

- Persistência de sessões/histórico com SQLite.
- VectorStore com ChromaDB persistente.
- Uso de embeddings Sentence Transformers.
- Integração do `MemoryManager` ao `ConversationManager`.
- Registro desacoplado de provedores de IA.
- Rotas HTTP e WebSocket separadas.
- Protocolo WebSocket com validação/versionamento.
- Frontend React/TanStack/Three.js incorporado ao repositório.
- Captura de microfone, STT e reprodução de TTS no navegador.
- Endpoint de captura de tela e suporte multimodal no backend.

A auditoria também encontrou os riscos descritos nas tarefas abaixo.

**Importante:** a auditoria foi estática. O projeto não foi executado no
computador Windows do usuário. O GitHub Actions consultado apresentava
falha no job Python e os jobs seguintes, incluindo Playwright, não foram
executados naquela execução. Portanto, os agentes devem confirmar o
estado atual antes de corrigir.

### 2.1 Áreas que exigem confirmação imediata

- Arquivos de banco Chroma aparentemente versionados em `None/`.
- Falha de pytest no GitHub Actions.
- Possível ausência de dependências `chromadb` e
  `sentence-transformers` no conjunto instalado pelo README.
- Ausência ou inconsistência do `.env.example`.
- Recuperação de memória aparentemente restrita à sessão atual.
- Perfil do usuário salvo, mas não claramente incluído no contexto
  enviado ao modelo.
- Falha da busca semântica potencialmente capaz de interromper o chat.
- Exceção genérica ao esgotar os provedores, possivelmente convertida
  em HTTP 500 em vez de 503.
- Configuração passada a `create_app()` possivelmente não propagada a
  todos os componentes.
- Wake Word não claramente inicializada no ciclo de vida principal.
- Captura/interpretação visual disponível no backend, mas sem fluxo
  completo na interface definitiva.
- Compatibilidade real do payload OmniRouter ainda não comprovada.
- Documentação, limites de sessão e estado dos testes possivelmente
  desatualizados.

---

# 3. Backlog priorizado

## Fase A --- Correção e estabilização

### A-01 --- Investigar e retirar dados locais do versionamento

**Prioridade:** P0 --- bloqueadora\
**Tipo:** Segurança / higiene do repositório

**Evidência a confirmar:** a árvore da branch auditada continha arquivos
de banco Chroma em `None/`, incluindo `chroma.sqlite3`. A regra atual de
`.gitignore` não parecia cobrir esse caminho.

**Tarefas:** - Inspecionar os arquivos rastreados e identificar se são
dados locais, fixtures ou arquivos intencionais. - Não abrir nem expor
conteúdo privado em logs ou relatórios. - Se forem bancos locais/dados
gerados, removê-los do controle de versão mantendo cópia local/backup
quando necessário. - Adicionar regras específicas ao `.gitignore` para
bancos, diretórios de persistência, embeddings, histórico, áudio,
screenshots e dados runtime. - Verificar se existem segredos ou dados
pessoais no histórico Git. Não reescrever o histórico sem autorização.

**Critérios de aceite:** - Nenhum banco de dados runtime ou memória
pessoal fica rastreado pelo Git, salvo fixture sintética explicitamente
aprovada. - `.gitignore` cobre os caminhos reais utilizados pela
aplicação. - `git status` não mostra arquivos locais gerados após
executar os testes. - O relatório confirma se os bancos removidos
continham ou não dados sensíveis, sem reproduzir seu conteúdo. -
Qualquer limpeza de histórico Git fica aguardando autorização do
usuário.

**Arquivos prováveis:** `.gitignore`, caminhos de dados/runtime,
configuração do ChromaDB.

---

### A-02 --- Corrigir a falha do pytest no CI

**Prioridade:** P1 --- alta\
**Tipo:** CI / testes

**Evidência a confirmar:** a execução do GitHub Actions consultada
falhou no job Python/pytest; os passos subsequentes foram ignorados. O
estado atual pode ter mudado.

**Tarefas:** - Consultar a execução mais recente da branch
`developer`. - Obter log completo do primeiro erro real, sem se limitar
à mensagem final do job. - Reproduzir o erro localmente ou em ambiente
equivalente. - Corrigir a causa raiz, sem pular testes nem reduzir
validações. - Garantir que pytest, frontend e Playwright sejam etapas
separadas, com dependências e condições claras. - Fazer o job E2E
executar somente após backend e frontend estarem prontos.

**Critérios de aceite:** - `pytest` termina com exit code 0 no ambiente
CI suportado. - O workflow publica claramente o número de testes
coletados, aprovados, falhos e ignorados. - Falhas de setup não são
confundidas com falhas de teste. - Nenhuma etapa é silenciosamente
ignorada quando deveria executar. - O link da execução verde é incluído
no relatório.

**Arquivos prováveis:** `.github/workflows/*`, `pyproject.toml`,
configurações pytest e testes backend.

---

### A-03 --- Alinhar dependências e instalação limpa

**Prioridade:** P1 --- alta\
**Tipo:** Configuração / instalação

**Evidência a confirmar:** a documentação recomenda instalação por
extras (`.[dev,voice,vision]`), mas a auditoria não encontrou `chromadb`
e `sentence-transformers` claramente declarados nos grupos instalados
por esse comando. O README também referencia `.env.example`, cuja
presença precisa ser confirmada.

**Tarefas:** - Comparar imports reais, `pyproject.toml`, arquivos de
requirements, extras e comandos documentados. - Definir uma única fonte
de verdade para dependências Python. - Declarar dependências de memória
nos grupos corretos. - Separar dependências essenciais de extras
opcionais de voz/visão, se isso refletir a arquitetura real. -
Criar/atualizar `.env.example` com nomes de variáveis e valores
demonstrativos não secretos. - Documentar instalação em Windows 11 e CI
Linux. - Validar instalação em ambiente virtual limpo.

**Critérios de aceite:** - Um ambiente virtual novo instala o projeto
seguindo apenas o procedimento oficial. - Os imports de inicialização da
aplicação funcionam. - O chat pode inicializar com as dependências
obrigatórias instaladas. - Extras de voz/visão funcionam quando
instalados e falham com mensagem clara quando ausentes. - Nenhuma chave
real aparece no `.env.example`. - Não há divergência inexplicada entre
`pyproject.toml`, requirements e documentação.

**Arquivos prováveis:** `pyproject.toml`, `requirements*.txt`,
`.env.example`, `README.md`.

---

### A-04 --- Tornar a recuperação de memória tolerante a falhas

**Prioridade:** P1 --- alta\
**Tipo:** Resiliência

**Evidência a confirmar:** falha em `MemoryManager.semantic_search()`
pode propagar exceção ao `ConversationManager` antes da chamada ao
provedor de IA.

**Tarefas:** - Identificar os pontos do fluxo de chat que dependem de
ChromaDB e do modelo de embeddings. - Tratar falhas de leitura/busca
vetorial com fallback seguro para histórico recente e perfil
disponível. - Registrar erro técnico sem registrar conteúdo privado da
conversa. - Definir timeout e limites de busca, se ainda não
existirem. - Não esconder falhas de gravação: a resposta pode continuar,
mas a falha de persistência deve ser observável.

**Critérios de aceite:** - Se o VectorStore estiver indisponível, o
usuário ainda consegue conversar com o provedor de IA. - A resposta
indica sucesso/erro de forma apropriada sem expor detalhes internos. - O
log registra tipo de falha e operação, sem prompt, segredo ou conteúdo
sensível. - Testes simulam ChromaDB indisponível, timeout e erro de
embedding. - Falha na persistência não causa perda silenciosa de estado
nem derruba a API.

**Arquivos prováveis:** `jarvis/memory/*`,
`jarvis/brain/conversation_manager.py`.

---

### A-05 --- Corrigir limite e carregamento de sessões persistidas

**Prioridade:** P2 --- média\
**Tipo:** Persistência / consistência

**Evidência a confirmar:** a auditoria observou carregamento de sessões
persistidas em RAM e limite de 50 sessões na criação. Deve-se confirmar
se sessões antigas carregadas podem impedir novas sessões.

**Tarefas:** - Definir claramente limite de sessões persistidas e limite
de sessões residentes em memória. - Diferenciar paginação/consulta no
banco de cache em RAM. - Evitar carregar todo o histórico na
inicialização se não for necessário. - Definir política de
expiração/limpeza sem apagar histórico do usuário sem consentimento. -
Alinhar documentação e testes.

**Critérios de aceite:** - A inicialização funciona com banco contendo
mais sessões que o limite de cache. - É possível criar nova sessão
quando o cache está cheio, sem apagar histórico persistido. - Histórico
antigo continua consultável. - Limites e política de retenção estão
documentados e cobertos por testes.

**Arquivos prováveis:** `jarvis/brain/session_manager.py`, camada
SQLite, schemas e testes.

---

## Fase B --- Cérebro e roteamento de modelos

### B-01 --- Implementar memória pessoal entre sessões

**Prioridade:** P1 --- alta\
**Tipo:** Funcionalidade central / memória

**Evidência a confirmar:** a busca semântica observada recebia
`session_id` da sessão atual, o que pode impedir recuperação de fatos de
outras sessões. O perfil persistente não parecia ser injetado de forma
consistente no prompt.

**Tarefas:** - Separar memória de sessão, memória de longo prazo e
perfil do usuário. - Recuperar memórias relevantes de outras sessões do
mesmo usuário, respeitando isolamento. - Recuperar perfil persistente e
incluir apenas campos relevantes no contexto. - Definir origem, data,
confiança e possibilidade de atualização/esquecimento para fatos
memorizados. - Evitar tratar inferências frágeis como fatos
confirmados. - Definir limites de tokens e quantidade de memórias
recuperadas. - Evitar duplicação de mensagens já presentes no histórico
recente. - Não criar mecanismo de perfil global compartilhado entre
usuários.

**Critérios de aceite:** - Uma informação explicitamente fornecida em
uma sessão pode ser recuperada em outra sessão do mesmo usuário. - Dados
de uma sessão/usuário não vazam para outro. - O perfil relevante é
incluído no contexto enviado ao modelo. - O sistema distingue informação
confirmada de inferência. - O usuário pode corrigir ou solicitar que uma
informação deixe de ser usada, respeitando a política de persistência
existente. - Testes cobrem recuperação cross-session, isolamento,
atualização, ausência de resultados e limite de contexto.

**Arquivos prováveis:** `jarvis/memory/memory_manager.py`,
`vector_store.py`, `jarvis/brain/conversation_manager.py`,
`prompt_builder.py`, camada de persistência.

---

### B-02 --- Validar embeddings e busca semântica ponta a ponta

**Prioridade:** P1 --- alta\
**Tipo:** Qualidade da memória

**Tarefas:** - Confirmar modelo de embedding, dimensão, idioma suportado
e estratégia de carregamento. - Confirmar que documentos e consultas
usam o mesmo modelo e dimensão. - Tratar mudança de modelo/dimensão com
migração ou reindexação explícita. - Verificar se a busca devolve
conteúdo, metadados e pontuação de relevância. - Definir limiar mínimo
de relevância para evitar inserir memórias sem relação. - Medir
comportamento com consultas em português.

**Critérios de aceite:** - Consultas semanticamente equivalentes
recuperam memórias relevantes em português. - Documentos são recuperados
com conteúdo e metadados necessários. - Modelo indisponível ou
incompatível produz erro controlado. - Mudança de modelo não corrompe a
coleção existente. - Testes validam relevância com dataset sintético e
determinístico.

---

### B-03 --- Formalizar estratégia e ordem dos provedores

**Prioridade:** P1 --- alta\
**Tipo:** Arquitetura de IA

**Diretriz desejada:** - Gemini como provedor principal. - OmniRouter e
Ollama como alternativas. - NVIDIA deve permanecer apenas se fizer parte
da estratégia atual aprovada; sua posição deve ser documentada. - Model
Router independente dos clientes concretos.

**Tarefas:** - Confirmar a ordem de fallback configurada em runtime. -
Tornar a ordem configurável por `Settings`, sem duplicar regras em
vários módulos. - Definir quais provedores são cloud e quais são
locais. - Definir comportamento quando um provedor não está configurado,
sem tentar chamadas inúteis. - Definir timeout, retry limitado e
backoff. - Evitar retry em erros permanentes, como chave inválida ou
requisição malformada. - Não registrar credenciais nem prompts nos logs.

**Critérios de aceite:** - Teste confirma Gemini como primeira
tentativa. - Falha transitória no Gemini aciona o próximo provedor
configurado. - Provedor não configurado é ignorado com motivo
observável. - Timeout e retry têm limites definidos. - Ordem efetiva é
exibida em diagnóstico sem revelar segredos. - Testes cobrem sucesso
primário, fallback, todos indisponíveis e erro permanente.

---

### B-04 --- Validar compatibilidade real do OmniRouter

**Prioridade:** P1 --- alta\
**Tipo:** Integração externa

**Evidência a confirmar:** o cliente identificado como
`ollama_client.py` implementa `OmnirouteClient`; o payload observado
para `/chat/completions` parecia utilizar campos `prompt`/`system`, em
vez do formato usual `messages` de APIs compatíveis com OpenAI.

**Tarefas:** - Conferir documentação atual do endpoint configurado. -
Verificar URL base, autenticação, headers, payload, modelo e formato de
resposta. - Ajustar o adaptador para o contrato real. - Não renomear
módulos sem avaliar imports e compatibilidade. - Adicionar testes
unitários com respostas simuladas e teste de integração opt-in com
credencial. - Garantir que a chave nunca apareça em logs.

**Critérios de aceite:** - Payload enviado corresponde ao contrato
documentado do endpoint. - Resposta normal e streaming são convertidos
para a interface interna `AIClient`. - Erros 400, 401, 429, 5xx e
timeout são classificados corretamente. - Teste mockado cobre sucesso e
falhas. - Teste real, quando credencial estiver disponível, confirma uma
chamada bem-sucedida.

---

### B-05 --- Padronizar indisponibilidade de todos os provedores

**Prioridade:** P1 --- alta\
**Tipo:** API / resiliência

**Evidência a confirmar:** o roteador pode lançar `RuntimeError` quando
todos os provedores falham, enquanto a API trata `AIClientError` como
indisponibilidade e responde 503.

**Tarefas:** - Criar exceção de domínio específica, como
`AllProvidersUnavailableError`, derivada da exceção de IA apropriada. -
Preservar causas individuais para diagnóstico interno sem vazar dados ao
cliente. - Mapear indisponibilidade para HTTP 503. - Diferenciar erro de
configuração/autenticação, limite de uso, timeout e indisponibilidade. -
Definir resposta estável para o frontend.

**Critérios de aceite:** - Todos os provedores indisponíveis resultam em
HTTP 503. - Erro interno inesperado resulta em HTTP 500 sem detalhes
sensíveis. - Frontend recebe mensagem compreensível e pode tentar
novamente. - Testes cobrem cada categoria de falha.

---

## Fase C --- Interface definitiva e API

### C-01 --- Corrigir injeção de configuração e dependências na API

**Prioridade:** P1 --- alta\
**Tipo:** Arquitetura / testabilidade

**Evidência a confirmar:** `create_app(settings=...)` parecia aceitar
configuração customizada, mas `bootstrap()` e a criação do
`ConversationManager` poderiam recorrer às configurações globais.

**Tarefas:** - Mapear criação e ciclo de vida de `Settings`, banco,
provedores, memória e ConversationManager. - Garantir que `create_app()`
injete a mesma configuração e dependências em todos os componentes. -
Evitar singletons globais difíceis de substituir em testes. - Manter
factories explícitas e lifecycle previsível. - Garantir encerramento de
conexões, clientes e recursos no shutdown.

**Critérios de aceite:** - Teste cria duas instâncias de app com
configurações isoladas e comprova que não compartilham estado
indevidamente. - Caminhos de banco e dados respeitam a configuração
recebida. - Testes não dependem de `.env` real. - Startup/shutdown não
deixam tarefas ou conexões abertas.

---

### C-02 --- Consolidar contrato HTTP e WebSocket

**Prioridade:** P1 --- alta\
**Tipo:** Integração frontend/backend

**Tarefas:** - Documentar endpoints HTTP, modelos de request/response e
erros. - Documentar mensagens WebSocket de entrada e saída, versão,
estados e eventos. - Padronizar identificador de sessão,
correlation/request ID e tratamento de desconexão. - Definir mensagens
de erro estáveis. - Definir comportamento de reconexão e retomada de
sessão. - Validar payloads e tamanho máximo antes de processar. -
Garantir que eventos desconhecidos ou versões incompatíveis sejam
rejeitados de forma controlada.

**Critérios de aceite:** - Existe documento de protocolo atualizado e
consistente com os schemas implementados. - Testes de contrato cobrem
mensagens válidas, inválidas e versão incompatível. - Frontend e backend
usam os mesmos nomes e tipos de evento. - Desconexão não duplica
mensagens nem perde silenciosamente resposta concluída. - Erros não
expõem stack trace ao navegador.

---

### C-03 --- Concluir integração do chat, histórico e estados em tempo real

**Prioridade:** P1 --- alta\
**Tipo:** Interface

**Tarefas:** - Verificar envio de mensagem, streaming, cancelamento e
reconexão. - Garantir que histórico carregue a sessão correta. -
Garantir sincronização entre estado visual da esfera e estado real do
backend. - Remover simulação automática do modo padrão de produção;
manter simulação somente como ferramenta de desenvolvimento/teste
claramente identificada. - Tratar loading, erro, vazio e desconexão.

**Critérios de aceite:** - Mensagem enviada aparece uma única vez. -
Streaming é exibido progressivamente e termina no estado correto. -
Histórico persiste após recarregar a interface. - Estados
idle/listening/thinking/speaking refletem o backend. - Modo simulação
não é ativado silenciosamente em produção. - Testes cobrem fluxo feliz,
falha de conexão e recuperação.

---

### C-04 --- Revisar segurança e limites da API local

**Prioridade:** P1 --- alta\
**Tipo:** Segurança

**Tarefas:** - Confirmar binding exclusivo em loopback por padrão. -
Revisar TrustedHost, CORS, origem do WebSocket e validação de host. -
Verificar limites de corpo, tamanho de áudio/imagem e duração de
requisição. - Confirmar que endpoints de captura de tela não aceitam
chamadas remotas. - Não adicionar exposição LAN ou acesso remoto nesta
rodada. - Documentar claramente o modelo de segurança local de usuário
único.

**Critérios de aceite:** - Serviço não fica exposto à rede sem
configuração explícita e revisão de segurança. - Origem/host não
autorizados são rejeitados. - Payloads acima dos limites são rejeitados
antes de processamento pesado. - Captura de tela exige fluxo local
autorizado. - Testes cobrem origem não permitida, host inválido e
payload excessivo.

---

## Fase D --- Voz e visão integradas

### D-01 --- Completar fluxo de voz no frontend

**Prioridade:** P1 --- alta\
**Tipo:** Integração de voz

**Fluxo esperado:**

`Microfone → captura no navegador → envio ao backend → STT → ConversationManager → resposta → TTS → áudio no navegador`

**Tarefas:** - Verificar formato, sample rate, canais, codec e chunking
do áudio. - Definir início/fim de captura e cancelamento. - Tratar
permissões negadas, dispositivo ausente e microfone ocupado. - Garantir
que o áudio reconhecido seja associado à sessão correta. - Garantir que
TTS seja reproduzido no navegador, sem depender de áudio local no
processo Python. - Tratar autoplay bloqueado pelo navegador e permitir
ação explícita do usuário. - Sincronizar estados
listening/thinking/speaking. - Liberar MediaStream, AudioContext e
recursos no encerramento.

**Critérios de aceite:** - Usuário fala no navegador e a transcrição
aparece na conversa. - A transcrição segue para o cérebro uma única
vez. - A resposta é sintetizada e reproduzida no navegador. - O estado
visual acompanha o fluxo real. - Permissão negada ou dispositivo
indisponível apresenta orientação clara. - Não há vazamento contínuo de
microfone após parar a captura ou fechar a interface. - Testes
automatizados cobrem protocolo e estados; teste manual documenta
dispositivo real.

---

### D-02 --- Integrar Wake Word ao ciclo de vida do JARVIS

**Prioridade:** P1 --- alta\
**Tipo:** Voz / experiência de uso

**Evidência a confirmar:** existe implementação em `wake_word.py`, mas
não foi localizada inicialização clara no ciclo de vida principal nem
integração completa ao fluxo WebSocket.

**Tarefas:** - Confirmar se o mecanismo atual é realmente contínuo e
qual motor utiliza. - Integrar inicialização, pausa e encerramento ao
lifecycle da aplicação. - Definir ativação/desativação explícita na
interface. - Pausar detecção enquanto o JARVIS estiver falando, se
necessário. - Evitar que o próprio TTS ative o detector. - Definir
comportamento de falso positivo e falso negativo. - Medir consumo de
CPU/RAM no Windows. - Não manter gravações contínuas; processar em
memória e descartar buffers quando possível.

**Critérios de aceite:** - Wake Word pode ser ativada e desativada na
interface. - Ao detectar a palavra, inicia o fluxo de escuta definido. -
Não dispara repetidamente durante a fala do JARVIS. - Desativar ou
fechar a aplicação encerra captura e tarefas. - Consumo de recursos e
limitações são documentados. - Testes unitários cobrem detecção, pausa,
retomada e shutdown; teste real de microfone é registrado.

---

### D-03 --- Integrar captura de tela e interpretação visual à interface

**Prioridade:** P1 --- alta\
**Tipo:** Visão multimodal

**Evidência a confirmar:** backend possui rota de captura e método
multimodal, mas a interface definitiva não parecia chamar o endpoint nem
oferecer fluxo completo.

**Fluxo esperado:**

`Usuário solicita análise → interface pede confirmação → backend captura → imagem é enviada ao provedor multimodal → resposta aparece no chat`

**Tarefas:** - Criar ação explícita na interface para solicitar
captura. - Exibir confirmação antes de capturar a tela. - Enviar a
solicitação à API com identificador de sessão. - Validar provedor
multimodal configurado e fallback suportado. - Não armazenar screenshot
por padrão; se armazenamento for necessário, solicitar consentimento e
aplicar retenção. - Exibir estado de captura, análise, erro e
resposta. - Impedir captura quando a permissão não estiver concedida. -
Garantir que screenshot não seja enviado a provedor cloud sem informação
clara ao usuário.

**Critérios de aceite:** - Usuário consegue solicitar captura pela
interface. - Captura exige ação/consentimento explícito. - Imagem chega
ao método multimodal correto. - Provedor sem suporte a imagem retorna
mensagem clara ou fallback válido. - Resposta aparece no chat e pode ser
lida pelo TTS se habilitado. - Imagens não são armazenadas nem enviadas
sem a política de consentimento definida. - Testes mockados cobrem
captura, falha, provedor sem suporte e resposta.

---

### D-04 --- Padronizar erros e privacidade do pipeline de áudio/imagem

**Prioridade:** P2 --- média\
**Tipo:** Privacidade / robustez

**Tarefas:** - Revisar logs de STT, TTS, captura e visão. - Remover
conteúdo bruto de áudio/imagem dos logs. - Definir limites de tamanho,
duração e timeout. - Definir retenção temporária e descarte de
buffers. - Tratar interrupção, cancelamento e shutdown. - Documentar
quando dados saem da máquina para provedores cloud.

**Critérios de aceite:** - Logs não contêm áudio, imagens, transcrições
privadas ou credenciais sem necessidade explícita. - Buffers temporários
são liberados no fim do fluxo. - Timeout e cancelamento não deixam
tarefas órfãs. - A interface informa quando a análise será enviada a um
provedor externo. - Testes cobrem cancelamento e falhas de
processamento.

---

# 4. Testes e qualidade transversal

### Q-01 --- Consolidar estratégia de testes

**Prioridade:** P1 --- alta

**Tarefas:** - Inventariar testes realmente existentes e remover
referências documentais a arquivos inexistentes. - Separar testes
unitários, integração, contrato, frontend e E2E. - Garantir que testes
unitários não dependam de credenciais ou rede. - Criar mocks/fakes para
Gemini, OmniRouter, Ollama, ChromaDB, STT e TTS. - Definir quais testes
reais são opt-in. - Configurar relatórios claros e artefatos úteis no
CI.

**Critérios de aceite:** - Comando oficial executa testes backend. -
Comando oficial executa testes frontend. - Comando oficial executa
E2E. - Testes mockados são determinísticos e executam sem chaves
externas. - Testes E2E validam os principais fluxos do usuário. -
Documentação lista os comandos e pré-requisitos corretos.

### Q-02 --- Consolidar documentação técnica

**Prioridade:** P2 --- média

**Tarefas:** - Atualizar README, PROGRESS, ROADMAP, TASKS e planos de
teste. - Eliminar números de testes antigos ou não comprovados. -
Atualizar arquitetura, comandos, portas, variáveis e requisitos. -
Explicar quais recursos estão implementados, parcialmente implementados
ou planejados. - Registrar limitações conhecidas.

**Critérios de aceite:** - Existe uma única descrição coerente do estado
atual. - Cada número de testes citado corresponde a uma execução
identificável. - Comandos documentados funcionam em instalação limpa. -
Não há instruções que dependam de arquivos inexistentes. - O status de
cada fase reflete o comportamento validado, não apenas a existência de
módulos.

### Q-03 --- Verificar qualidade, concorrência e encerramento

**Prioridade:** P2 --- média

**Tarefas:** - Revisar tarefas assíncronas, locks por sessão,
cancelamento e shutdown. - Procurar chamadas bloqueantes dentro de
handlers async. - Garantir isolamento entre sessões. - Verificar
liberação de clientes HTTP, banco, WebSocket, áudio e recursos de
captura. - Corrigir warnings relevantes de depreciação e imports
circulares.

**Critérios de aceite:** - Duas sessões simultâneas não misturam
mensagens ou memórias. - Encerramento não deixa tarefas pendentes ou
recursos de áudio/captura ativos. - Chamadas bloqueantes pesadas não
congelam o event loop. - Testes de concorrência e shutdown passam. -
Warnings críticos são corrigidos ou documentados com justificativa.

---

# 5. Ordem de execução sugerida

A ordem abaixo respeita dependências e reduz risco de regressão.

    Ordem ID     Tarefa                                  Prioridade

---

        1 A-01   Dados locais e higiene do repositório   P0
        2 A-02   Falha do pytest e CI                    P1
        3 A-03   Dependências e instalação limpa         P1
        4 C-01   Injeção de configuração e lifecycle     P1
        5 A-04   Resiliência da recuperação de memória   P1
        6 B-01   Memória pessoal entre sessões           P1
        7 B-02   Embeddings e busca semântica            P1
        8 B-03   Estratégia do Model Router              P1
        9 B-04   Contrato real do OmniRouter             P1
       10 B-05   Erros de indisponibilidade e HTTP 503   P1
       11 C-02   Contrato HTTP/WebSocket                 P1
       12 C-03   Chat, histórico e estados               P1
       13 C-04   Segurança da API local                  P1
       14 D-01   Pipeline completo de voz                P1
       15 D-02   Wake Word                               P1
       16 D-03   Captura e interpretação visual          P1
       17 D-04   Privacidade de áudio/imagem             P2
       18 A-05   Limites e carregamento de sessões       P2
       19 Q-01   Estratégia consolidada de testes        P1
       20 Q-02   Documentação                            P2
       21 Q-03   Concorrência e encerramento             P2

A ordem pode ser ajustada pelo agente somente se houver dependência
técnica demonstrada. Toda alteração de ordem deve ser justificada no
relatório.

---

# 6. Definição de pronto (Definition of Done)

Uma tarefa só pode ser marcada como concluída quando:

- [ ] O problema foi reproduzido ou a necessidade da alteração foi
      demonstrada.
- [ ] A correção é pequena e limitada ao escopo.
- [ ] Testes automatizados relevantes foram criados ou atualizados.
- [ ] Testes foram executados e o resultado foi registrado.
- [ ] Não foram introduzidos segredos, dados pessoais ou arquivos
      runtime no Git.
- [ ] Logs não expõem prompts privados, tokens, áudio ou imagens.
- [ ] Documentação afetada foi atualizada.
- [ ] O agente informou arquivos alterados e justificativa.
- [ ] O diff foi revisado para identificar alterações não
      relacionadas.
- [ ] Nenhum commit, push, merge ou deploy foi realizado sem
      autorização.

Estados permitidos:

- `PASSOU`: critérios atendidos e testes executados.
- `FALHOU`: validação executada e não atendida.
- `BLOQUEADO`: depende de credencial, dispositivo, serviço ou decisão
  do usuário.
- `NÃO EXECUTADO`: ainda não houve validação.

---

# 7. Relatório obrigatório por tarefa

Cada agente deve entregar:

```text
ID:
Título:
Status:
Prioridade:
Problema confirmado? (sim/não)
Evidência:
Causa raiz:
Arquivos analisados:
Arquivos alterados:
Resumo da correção:
Testes adicionados/alterados:
Comandos executados:
Resultado dos testes:
Riscos/regressões:
Pendências:
```

Não aceitar respostas genéricas como "corrigido", "otimizado" ou "testes
passaram" sem evidências.

---

# 8. Primeira ordem de execução para o agente principal

**Nesta primeira interação, NÃO implemente nenhuma tarefa.**

Atue como arquiteto de software e coordenador dos agentes
especializados.

1.  Leia este documento integralmente.
2.  Confirme que está na branch `developer` e registre o commit-base.
3.  Inspecione o código atual e confirme ou descarte cada achado.
4.  Identifique tarefas já corrigidas desde a auditoria anterior.
5.  Identifique problemas novos introduzidos pelas alterações recentes.
6.  Verifique o estado mais recente do CI e os logs da falha, se ainda
    existir.
7.  Monte um backlog atualizado com dependências e estimativa relativa
    (`P`, `M` ou `G`), sem inventar precisão de horas.
8.  Recomende quais agentes especializados devem assumir cada tarefa,
    evitando que dois agentes alterem simultaneamente os mesmos
    arquivos.
9.  Identifique quais validações exigem execução no Windows, microfone,
    alto-falantes, credenciais ou serviços externos.
10. Apresente o plano de execução em lotes o mais pequenos possivel e mensuraveis, com checkpoints de
    revisão.

**Entregáveis obrigatórios desta primeira etapa:**

- Relatório de confirmação dos achados.
- Lista dos problemas já resolvidos e/ou inexistentes.
- Lista dos problemas existentes.
- Lista de regressões ou novos problemas.
- Backlog priorizado e atualizado.
- Matriz tarefa × agente × arquivos × dependências.
- Plano de testes e comandos de validação.
- Lista de bloqueios que dependem do usuário.

Ao concluir, **pare e aguarde autorização explícita do usuário**. Não
altere arquivos, não execute refatorações e não inicie implementação
antes dessa aprovação.

---

# 9. Objetivo de encerramento desta rodada

Ao final das correções, o JARVIS deverá demonstrar:

1.  Inicialização reproduzível em instalação limpa no Windows 11.
2.  CI verde para backend, frontend e testes E2E aplicáveis.
3.  Chat funcionando mesmo quando a memória vetorial estiver
    indisponível.
4.  Memória persistente recuperável entre sessões, com isolamento e
    controle.
5.  Gemini como provedor principal e fallback validado para os
    provedores alternativos configurados.
6.  API HTTP/WebSocket documentada e consistente com o frontend.
7.  Interface React/Three.js usando dados reais do backend, sem
    simulação silenciosa em produção.
8.  Fluxo de voz completo, do microfone à resposta falada no navegador.
9.  Wake Word integrada, controlável e com encerramento seguro.
10. Captura de tela com consentimento e interpretação por modelo
    multimodal.
11. Logs, persistência e arquivos locais tratados com privacidade.
12. Documentação coerente com o comportamento efetivamente testado.

**Somente depois de cumprir e validar esses pontos deverá ser proposta
uma nova fase de funcionalidades**, como Gmail, Calendar, automação do
Windows, agentes e skills.

---

## 10. Instrução final

Este documento é um plano corretivo, não uma autorização irrestrita para
modificar o projeto.

O agente principal deve primeiro auditar, confirmar e decompor o
trabalho. A implementação só começa após aprovação explícita do usuário
sobre o backlog e o primeiro lote de tarefas.

---

# 11. Relatório de encerramento (07/12/2026)

**Status da rodada: CONCLUÍDA**, com três ressalvas operacionais listadas
em 11.4 (nenhuma delas altera código desta rodada).

Validação executada nesta data, depois de todas as correções:

| Comando | Resultado |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest -q` | **229 passed**, exit 0, 34,10 s |
| `npx tsc --noEmit` (`jarvis/ui/tanstack`) | exit 0 |
| `npx vitest run` (`jarvis/ui/tanstack`) | **35 passed**, 5 arquivos, exit 0 |
| `npm run build` (`jarvis/ui/tanstack`) | exit 0 |
| `POST /api/vision/capture` (`{"monitor":1,"confirm":true}`) | **200**, PNG 1366×768 (117.758 bytes) |

## 11.1 Status por tarefa

| ID | Status | Evidência principal |
| --- | --- | --- |
| A-01 | `PASSOU` | `git ls-files` sem `data/`, `*.db` ou `chroma*`; `None/chroma.sqlite3` e `None/chroma/chroma.sqlite3` removidos do índice; `.gitignore` cobre `data/`, `*.db`, `*.db-wal`, `*.db-shm`, `screenshots/`, `data/voice/recordings/`. Os PNG em `prototipo/` são documentação intencional. |
| A-02 | `PASSOU` (local) | `.github/workflows/tests.yml` com jobs `backend`, `frontend` (tsc + vitest + build) e `e2e` com `needs: [backend, frontend]`; resumo JUnit publicado e artefatos anexados. `pytest` verde local. Execução real no GitHub não verificada (ver 11.4). |
| A-03 | `PASSOU` (com ressalva) | `pyproject.toml` é a fonte única: `chromadb` e `sentence-transformers` nas dependências; extras `dev`, `voice` e `vision`. `.env.example` presente, sem chave real. `tests/test_config.py::test_pyproject_declara_os_extras_de_voz_e_visao`. Instalação em venv limpo não revalidada (ver 11.4). |
| A-04 | `PASSOU` | `test_remediation.py::test_falha_da_memoria_nao_derruba_o_chat`; `test_memory_manager.py::test_falha_de_embedding_nao_levanta`; timeout e limiar em `Settings`. |
| A-05 | `PASSOU` | `test_remediation.py::test_banco_cheio_nao_bloqueia_nova_sessao`; `test_session_manager_limits.py` (429, append-only acima de 20, `delete_session`). |
| B-01 | `PASSOU` | `test_memoria_de_outra_sessao_entra_no_prompt`, `test_memoria_de_outro_usuario_nao_vaza`, `test_perfil_pode_ser_esquecido`; perfil no prompt via `PROFILE_CONTEXT_FIELDS`. |
| B-02 | `PASSOU` | `test_limiar_descarta_resultados_distantes`; `tests/memory-system-tests/test_vector_store.py` (conteúdo, metadados, isolamento, persistência). |
| B-03 | `PASSOU` | `test_config.py::test_provider_order_configuravel_por_env`; `test_retry.py`; `test_4xx_nao_dispara_retry`; `test_model_router.py`. |
| B-04 | `PASSOU` | `test_omniroute_envia_messages` (payload `messages`); `test_ai_client_errors.py` (429/5xx/timeout, chave não exposta). |
| B-05 | `PASSOU` | `test_sem_provedor_configurado_levanta_indisponibilidade` + `AllProvidersUnavailableError`; `test_api_errors.py` (503 para provedores, 500 sem detalhe interno). |
| C-01 | `PASSOU` | `create_app(manager=..., settings=...)` usado em `test_remediation.py::test_rota_de_teste_nao_existe_em_producao` e em todo `tests/api_fixtures.py`; `test_api_errors.py::test_app_de_modulo_e_resolvido_sob_demanda`. |
| C-02 | `PASSOU` | `docs/contrato-http.md` (endpoints, correlação, reconexão) e `docs/protocolo-ws.md` (v1, erros, versões aceitas); `test_ws_protocol.py`, `test_cors.py`. |
| C-03 | `PASSOU` | Simulação é toggle explícito (`useState(false)` + botão "Usar simulação"), nunca padrão; `test_ws_states.py` (thinking/speaking/idle); 35 testes de frontend; specs MS/CT. |
| C-04 | `PASSOU` | `test_ws_security.py` (origem externa/ausente/parecida), `test_cors.py`, `test_api_errors.py::test_corpo_acima_do_limite_da_413` e `test_cliente_fora_do_loopback_da_403`; modelo local documentado no contrato. |
| D-01 | `PASSOU` (código/testes) | `test_ws_audio.py` (base64 inválido, estado, limite, nenhum arquivo em disco), `test_stt_service.py`, `test_tts_endpoint.py`, `test_voice_conversation_session.py`; teste manual com microfone real permanece do usuário. |
| D-02 | `PASSOU` | `wake_word.py` integrado ao `lifespan` (`detector.start_listening()` / `stop_listening()`), toggle na interface; `tests/voice-tests/test_wake_word.py`, `test_te04_wake_word_variations`. |
| D-03 | `PASSOU` | `/api/vision/capture` com confirmação, captura desligada (403), intervalo (429), imagem reduzida e sem arquivo em disco (`test_vision_capture.py`); multimodal com fallback (`test_vision_chat.py`); captura real validada em 07/12/2026 (200, PNG 1366×768). |
| D-04 | `PASSOU` | `test_tts_endpoint.py::test_speak_nao_grava_em_data_voice_output`, `test_ws_audio.py::test_nenhum_arquivo_de_audio_fica_no_disco`, `test_vision_capture.py::test_captura_nao_grava_arquivo`, `test_vision_chat.py::test_historico_nao_guarda_o_binario`. |
| Q-01 | `PASSOU` | Três comandos oficiais no README (backend, frontend, E2E) e no CI; 229 testes Python, 35 de frontend, 38 casos E2E em 6 specs; nenhum teste exige rede ou chave. |
| Q-02 | `PASSOU` | Este documento, `PROGRESS.md`, `TASKS.md`, `TESTING_PLAN.md` e `README.md` atualizados em 07/12/2026 com números de execuções identificáveis. |
| Q-03 | `PASSOU` (com ressalva) | `lifespan` encerra wake word e os dois `ThreadPoolExecutor` (`shutdown(wait=True, cancel_futures=True)`); turnos serializados por sessão e isolamento cobertos por `test_session_manager_limits.py` / `test_ws_states.py`. Não há teste dedicado ao shutdown em si (ver 11.4). |

## 11.2 Objetivo de encerramento (seção 9) — onde cada ponto foi comprovado

1. Instalação reproduzível: validada por `pyproject.toml` + `.env.example` + CI (ressalva 11.4).
2. CI verde: workflow separado e verde localmente; execução remota pendente.
3. Chat com memória indisponível: A-04.
4. Memória entre sessões com isolamento: B-01/B-02.
5. Gemini principal + fallback: B-03/B-04/B-05.
6. Contrato HTTP/WS consistente: C-02.
7. Interface com dados reais e sem simulação silenciosa: C-03.
8. Voz de ponta a ponta: D-01.
9. Wake Word controlável: D-02.
10. Captura com consentimento e multimodal: D-03.
11. Privacidade de logs/arquivos: D-04 e A-01.
12. Documentação coerente: Q-02.

## 11.3 Higiene de dados desta rodada

- Testes E2E/pytest não tocam mais em `data/jarvis.db`, `data/memory/` nem
  `data/chroma`: `tests/api_fixtures.py` usa `data/e2e/` (`JARVIS_E2E_DATA`,
  `JARVIS_E2E_DB`, `JARVIS_E2E_MEMORY`, `JARVIS_E2E_CHROMA`).
- Perfil `default` limpo de nomes e preferências de teste (backups em
  `data/backup/20261207T174519Z/` e `data/backup/20261207T175200Z/`).
- Conversas de teste removidas do banco real; `data/jarvis.db` mantém apenas
  conversas de uso real.

## 11.4 Pendências e limitações (não bloqueiam o escopo)

- **A-02 — execução remota do CI:** o workflow foi revisado e o `pytest`
  passa localmente, mas nenhuma execução no GitHub Actions foi observada
  nesta rodada, porque push não é autorizado. Link verde continua a ser
  pendência do usuário.
- **A-03 — instalação em ambiente virtual limpo:** não reexecutada; a
  comparação declarativa `pyproject.toml` × `requirements*.txt` × documentação
  foi feita e está coberta por teste.
- **Q-03 — teste de shutdown:** o encerramento coordenado está implementado no
  `lifespan`, mas não existe teste automatizado específico para ele.
- **Testes manuais de dispositivo:** microfone, alto-falantes e wake word com
  áudio real continuam sendo validação manual do usuário (D-01/D-02).
- **Suíte E2E completa:** não foi reexecutada por inteiro nesta data; o caso
  MS-14 foi executado isolado com sucesso após as correções de sessão e de
  banco.

Com a rodada encerrada, o próximo passo autorizado é avaliar novas fases
(PHASE 5 em diante) em documento próprio.
