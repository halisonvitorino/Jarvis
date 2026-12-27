# PHASE 6 - WEB INTELLIGENCE

Plano do restante da fase que permite ao JARVIS pesquisar, ler e comparar
informações da internet e guardar o que aprendeu. A primeira parte da fase já
está no código. Cada incremento tem testes e flag própria. O sistema continua
funcional quando a rede ou um site falha.

## Objetivo

Permitir que o JARVIS responda usando dados atuais da internet com mais de uma
fonte: lê páginas, resume e extrai o que importa, compara fontes e salva
descobertas na memória quando o usuário pede. Toda leitura de página segue a
política de rede de `jarvis/core/net_safety.py`.

## Estado atual (já implementado)

| Item | Onde está | Situação |
| --- | --- | --- |
| Busca web sem chave | `jarvis/integrations/web_search.py` (`WebSearch`, `needs_web_search`, `extract_search_query`, `format_web_context`) | Feito: DuckDuckGo HTML, até 5 resultados, falha de rede devolve lista vazia |
| Data e hora atuais | `ConversationManager._local_reply` e `now_context()` no prompt | Feito: pergunta de hora/data não chama o modelo |
| Proteção de rede | `jarvis/core/net_safety.py` (`validate_url`, `ensure_public_host`) | Feito: usado pela busca e pela automação |
| Testes | `tests/test_web_realtime.py` | Feito |

O que falta é o escopo deste documento.

## Módulos

| Módulo | Responsabilidade |
| --- | --- |
| `jarvis/integrations/page_reader.py` | Baixar uma página pública e extrair o texto visível |
| `jarvis/integrations/web_research.py` | Pesquisa aprofundada, múltiplas consultas, deduplicação de fontes, citações e comparação |
| `jarvis/integrations/web_search.py` | Base atual: ganha os campos novos em `WebResult` (domínio e citação) sem quebrar o uso atual |
| `jarvis/memory/memory_manager.py` | Salvar descobertas e recuperá-las pela busca semântica |
| `jarvis/brain/conversation_manager.py` | Ligar pesquisa aprofundada e comando de salvar ao turno do chat |
| `jarvis/brain/prompt_builder.py` | Bloco de fontes numeradas e instrução de comparação e de descarte de instruções vindas da página |
| `jarvis/ui/routes_http.py` | `GET /api/web/status` com estado e limites das flags |
| `jarvis/core/config.py` | Flags novas com prefixo `JARVIS_` |

## Configuração

As flags novas ficam ligadas por padrão (decisão de 26/12/2026).
Documentar em `.env.example` e na tabela do `README.md`.

| Variável | Padrão | Uso |
| --- | --- | --- |
| `JARVIS_WEB_SEARCH_ENABLED` | `true` | Já existe. Liga a busca na web do chat |
| `JARVIS_WEB_SEARCH_MAX_RESULTS` | `5` | Já existe. Resultados por busca |
| `JARVIS_WEB_READ_ENABLED` | `true` | Liga a leitura do conteúdo das páginas |
| `JARVIS_WEB_READ_TIMEOUT_SECONDS` | `8` | Prazo de cada download de página |
| `JARVIS_WEB_READ_MAX_BYTES` | `1048576` | Limite de bytes lidos de cada página |
| `JARVIS_WEB_READ_MAX_CHARS` | `6000` | Limite de caracteres extraídos de cada página |
| `JARVIS_WEB_RESEARCH_ENABLED` | `true` | Liga a pesquisa aprofundada em várias consultas e fontes |
| `JARVIS_WEB_RESEARCH_MAX_QUERIES` | `3` | Consultas derivadas por pergunta |
| `JARVIS_WEB_RESEARCH_MAX_PAGES` | `3` | Páginas lidas por pergunta |
| `JARVIS_WEB_MAX_TOTAL_CHARS` | `12000` | Teto do texto de web que entra no prompt |
| `JARVIS_WEB_COMPARE_ENABLED` | `true` | Liga o modo de comparação de fontes |
| `JARVIS_WEB_SAVE_ENABLED` | `true` | Permite salvar descobertas na memória pelo chat |

## Funcionalidades

### 1. Leitura e extração de páginas

- `PageReader.read(url)` valida a URL com `validate_url`, chama
  `ensure_public_host` e faz `GET` com `User-Agent` próprio, prazo e limite de
  bytes. Sem cookies e sem credenciais.
- Redirecionamentos são seguidos à mão, até 3 saltos. Cada destino passa por
  `validate_url` e `ensure_public_host`. Redirecionar para host local ou
  privado é recusado.
- Aceita apenas `text/html`, `text/plain` e `application/xhtml+xml`. Outros
  tipos devolvem erro claro e a página é ignorada.
- O extrator usa `HTMLParser` da biblioteca padrão. Remove `script`, `style`,
  `noscript`, `nav`, `footer` e `form`. Junta linhas e limita a
  `JARVIS_WEB_READ_MAX_CHARS`.
- A extração respeita o `charset` do cabeçalho, do BOM ou do `<meta>`;
  sem declaração, tenta UTF-8 e cai para `windows-1252` (validado em página
  Latin-1 real do Planalto em 26/12/2026).
- Sem dependência obrigatória nova. Uma biblioteca de extração (ex.:
  `trafilatura`) só entra se a extração simples não bastar nos testes manuais.

### 2. Resumo e extração de informações

- `extract_relevant(text, query, max_chars)` escolhe parágrafos e frases por
  sobreposição de termos com a consulta, na ordem original do texto, sem
  chamada extra ao modelo. Mantém o início da página como reserva quando nada
  casa com a consulta.
- O texto extraído entra no prompt no bloco de fontes, marcado como dados não
  confiáveis: o modelo recebe a instrução de ignorar ordens escritas dentro da
  página.
- O resumo final continua sendo responsabilidade do modelo do chat. Não há
  resumo em rota separada nesta fase.

### 3. Pesquisa aprofundada e múltiplas fontes

- `needs_deep_research(message)` reconhece pedidos explícitos: `pesquise a
  fundo`, `pesquise em várias fontes`, `compare`, `me resuma a página <url>` e
  similares. Requer `JARVIS_WEB_RESEARCH_ENABLED=true`.
- `build_queries(message)` gera até `JARVIS_WEB_RESEARCH_MAX_QUERIES`
  consultas: a consulta original, a consulta sem o prefixo de pergunta e a
  consulta com `notícias`. Não repete consultas. Sem chamada extra ao modelo.
- `WebResearch.run(queries)` executa as buscas, junta os resultados, remove
  URLs repetidas e limita a duas URLs por domínio. Ordena por domínios
  distintos primeiro, para garantir fontes diferentes.
- Até `JARVIS_WEB_RESEARCH_MAX_PAGES` páginas são lidas com `PageReader`, uma
  por vez. Cada leitura tem o prazo `JARVIS_WEB_READ_TIMEOUT_SECONDS`. Página
  que falha é ignorada com log.
- O contexto final numera as fontes (`[1]`, `[2]`, ...) com título, URL, domínio
  e trecho. O prompt pede citação pelos números. O total de caracteres respeita
  `JARVIS_WEB_MAX_TOTAL_CHARS`; o que passar do teto é cortado pelo fim.

### 4. Comparação de fontes

- Com `JARVIS_WEB_COMPARE_ENABLED=true` e pedido de comparação (`compare ...`),
  o bloco de contexto inclui uma linha de concordância quando dois domínios
  diferentes trazem o mesmo trecho normalizado.
- O prompt ganha a instrução: apontar onde as fontes concordam, onde divergem
  e citar os números das fontes em cada afirmação.
- Sem fontes suficientes (menos de duas), a resposta informa isso e segue com
  uma fonte só. Não inventa comparação.

### 5. Salvar descobertas na memória

- Com `JARVIS_WEB_SAVE_ENABLED=true`, comandos no chat como `salve essa
  pesquisa`, `guarde isso` ou `salve o que você encontrou sobre <assunto>`
  gravam uma descoberta.
- `MemoryManager.save_discovery(query, summary, sources)` guarda uma entrada
  com consulta, resumo, lista de URLs com domínio e data/hora. A entrada vai
  para o armazenamento de memória e para o índice vetorial existente, com
  identificador próprio, para aparecer na busca semântica de turnos futuros.
- Uma descoberta por turno, no máximo. O texto salvo é o resumo que o modelo
  deu naquele turno, limitado a um tamanho fixo.
- O comando só grava quando a última pergunta do usuário pediu busca ou
  pesquisa na web. Em outra conversa, a resposta informa que não há pesquisa
  para salvar.
- Nada é salvo sem comando explícito e sem a flag. Descobertas podem ser
  apagadas com `forget_all_memories`, como o resto da memória.

### 6. Rotas

| Método | Rota | Ação |
| --- | --- | --- |
| GET | `/api/web/status` | Estado das flags e limites de web |

O chat e o WebSocket não ganham rota nova. A resposta continua pelo caminho
atual; o contexto de web só muda de tamanho e de conteúdo.

## Segurança

- Toda leitura de página passa por `validate_url` e `ensure_public_host`, em
  cada salto de redirecionamento.
- Só `http` e `https`. URL com credenciais é recusada. Host local, privado ou
  que não resolve é recusado.
- Limite de bytes por página, limite de caracteres por página e teto total no
  prompt. Nenhum download vai para o disco.
- A página é tratada como dado não confiável. O prompt manda ignorar instruções
  contidas no texto da página.
- Sem execução de JavaScript, sem cookies, sem login, sem envio de dados do
  usuário para sites.
- O log guarda o tipo de erro e, nas falhas de leitura, o domínio. O log nunca
  guarda a consulta nem o texto da página (regra D-04).
- Salvar descoberta exige flag ligada e comando explícito.

## Riscos

- **Injeção de prompt por página:** um site pode conter ordens para o modelo.
  Mitigação: bloco marcado como dado, instrução no prompt, sem ferramentas
  acionadas a partir do texto da página.
- **SSRF:** página ou redirecionamento pode apontar para a rede local.
  Mitigação: validação de host em cada salto, bloqueio de IP não global.
- **Latência:** ler 3 páginas pode somar vários segundos ao turno. Cada busca
  tem prazo próprio e cada leitura tem prazo próprio; o pior caso soma os dois.
  Mitigação: prazos curtos, limite de páginas, flags para desligar e leitura
  sequencial com prazo por página.
- **Contexto longo:** texto de página pode estourar o contexto ou o custo.
  Mitigação: extração por relevância e teto `JARVIS_WEB_MAX_TOTAL_CHARS`.
- **HTML do DuckDuckGo muda ou limita pedidos:** Mitigação: parser tolerante,
  falha devolve vazio, testes com HTML gravado.
- **Memória cresce sem controle:** Mitigação: uma descoberta por turno, texto
  limitado, remoção por `forget_all_memories`, índice já existente.
- **Extração ruim em páginas dinâmicas:** Mitigação: páginas sem texto útil
  são descartadas com log; sem dependência nova até a validação manual provar
  necessidade.

## Critérios de aceite

- [x] Com as flags novas desligadas (`JARVIS_WEB_READ_ENABLED=false`,
      `JARVIS_WEB_RESEARCH_ENABLED=false`, `JARVIS_WEB_COMPARE_ENABLED=false`
      e `JARVIS_WEB_SAVE_ENABLED=false`), o comportamento do chat é o atual e
      a suíte existente continua verde.
- [x] Leitura de página extrai texto visível, remove `script`/`style` e respeita
      `JARVIS_WEB_READ_MAX_CHARS`.
- [x] URL local, privada, com credenciais ou fora de `http`/`https` é recusada;
      redirecionamento para host privado é recusado.
- [x] Página maior que `JARVIS_WEB_READ_MAX_BYTES` é cortada e não derruba o
      turno.
- [x] Pesquisa aprofundada com duas ou mais fontes devolve contexto com fontes
      numeradas de domínios diferentes e sem URLs repetidas.
- [x] Página que falha ou demora é ignorada; o turno termina com as fontes que
      responderam.
- [x] Comparação cita as fontes pelos números e aponta concordância ou
      divergência quando há duas ou mais fontes; com uma fonte só, informa que
      não há comparação.
- [x] Com `JARVIS_WEB_SAVE_ENABLED=true`, `salve essa pesquisa` grava uma
      descoberta com consulta, resumo, URLs e data; a busca semântica de uma
      sessão nova recupera a descoberta.
- [x] Com `JARVIS_WEB_SAVE_ENABLED=false`, nenhum comando de salvar grava.
- [x] Cada módulo novo tem teste pytest com rede simulada (sem rede real nos
      testes).
- [x] Nenhuma consulta nem texto de página aparece no log.
- [x] `GET /api/web/status` mostra flags e limites.
- [x] Suíte completa verde (`pytest -q`, frontend e E2E): backend 545
      passed; frontend 77 passed (vitest); E2E 75 passed + 1 flaky MS-24,
      exit 0, em 26/12/2026.
- [x] Validação manual com 10 perguntas reais registrada em
      `docs/PROGRESS.md`, com tempo de resposta e falhas observadas.
      Concluída em 26/12/2026, 20:24: TC-01 a TC-16 e as 10 perguntas,
      primeiro sem modelo de chat e depois com modelo real (`gemini-3.5-flash-lite`),
      rede real e armazenamento temporário. Tempos e falhas observadas na
      seção "Validação manual com modelo de chat" de `docs/PROGRESS.md`
      (recuperação da descoberta no chat, citação de uma fonte só, resposta
      sem URL, bloco de fontes repetido e "Salvo." com a flag desligada).
      As seis falhas foram corrigidas e revalidadas em 26/12/2026, 21:00
      (ver "Falhas observadas e correções" em `docs/PROGRESS.md` e a seção
      10 de `test_plans/PHASE_6_WEB_INTELLIGENCE.md`). Suíte completa:
      548 passed.

## Ordem de implementação

1. Flags, `WebResult` com domínio e `GET /api/web/status`.
2. `page_reader.py`: leitura, redirecionamento seguro, extração de texto.
3. `extract_relevant`: resumo e extração por relevância.
4. `web_research.py`: consultas derivadas, múltiplas fontes, citações e limite
   total.
5. Comparação de fontes no contexto e no prompt.
6. `save_discovery` no `MemoryManager`, com comando no chat.
7. Validação manual e registro em `docs/PROGRESS.md`.

## Testes previstos

- `tests/test_web_page_reader.py`: extração HTML, remoção de tags, charset,
  limite de bytes, tipo de conteúdo, URL inválida, host privado,
  redirecionamento seguro.
- `tests/test_web_research.py`: geração de consultas, deduplicação, limite de
  domínios, fontes numeradas, teto de caracteres, falha de página sem quebrar o
  turno, comparação com duas e com uma fonte.
- `tests/test_web_save.py`: salva com flag ligada, não grava com flag desligada,
  recupera por busca semântica em sessão nova.
- `tests/test_web_realtime.py`: os testes atuais continuam verdes; a busca
  simples segue igual com as flags novas desligadas.
