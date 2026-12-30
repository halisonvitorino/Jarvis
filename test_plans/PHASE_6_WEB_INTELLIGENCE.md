# Test Plan: PHASE 6 - WEB INTELLIGENCE

## 1. Visão geral

**Projeto**: J.A.R.V.I.S - Just A Rather Very Intelligent System
**Fase**: 6 - Web Intelligence (`jarvis/integrations/page_reader.py`,
`jarvis/integrations/web_research.py`, `jarvis/integrations/web_search.py`,
`jarvis/memory/memory_manager.py`, `jarvis/brain/conversation_manager.py`,
`jarvis/brain/prompt_builder.py`, `jarvis/ui/routes_http.py`)
**Data do plano**: 2026-12-26
**Estado**: implementação concluída. Suíte Python verde (**564 passed** em 30/12/2026; ver seção 11).
Validação manual concluída em 26/12/2026: TC-01 a TC-16 e as 10 perguntas,
sem modelo de chat e com modelo real (`gemini-3.5-flash-lite`), rede real e
armazenamento temporário. As falhas observadas (AC-11/TC-12, AC-08/TC-09,
TC-08, TC-03, TC-13 e Q4) foram corrigidas e revalidadas no mesmo dia; ver
seção 10.

O JARVIS lê páginas públicas, faz pesquisa em várias fontes, compara fontes
e salva descobertas na memória quando o usuário pede. As cinco flags
`JARVIS_WEB_*_ENABLED` ficam `true` por padrão.

---

## 2. Escopo

### 2.1 Dentro do escopo

- Leitura de página pública: extração de texto, charset, redirecionamento.
- Busca simples na web e pesquisa aprofundada com fontes numeradas.
- Comparação de fontes.
- Comandos de salvar descoberta e recuperação na memória.
- Rota `GET /api/web/status` e efeito de flag desligada.
- Turno do chat sem erro 500 quando a rede ou o site falha.

### 2.2 Fora do escopo

- Fase 7 (External Integrations).
- Interface visual (nenhum arquivo de frontend foi alterado na Fase 6).
- Teste de carga e desempenho.

---

## 3. Pré-requisitos

1. `.env` na raiz com um provedor de modelo configurado (chave de API), para
   o chat responder.
2. As flags abaixo no `.env` (ou ausentes, porque o padrão é `true`):

   ```
   JARVIS_WEB_SEARCH_ENABLED=true
   JARVIS_WEB_READ_ENABLED=true
   JARVIS_WEB_RESEARCH_ENABLED=true
   JARVIS_WEB_COMPARE_ENABLED=true
   JARVIS_WEB_SAVE_ENABLED=true
   ```

3. Internet real ligada.
4. Iniciar o app:

   ```
   python scripts/start_dev.py
   ```

   O painel abre em `http://127.0.0.1:8080` e a API fica em
   `http://127.0.0.1:8001`. Pare com Ctrl+C.
5. Conferir a rota de status no navegador ou no terminal:

   ```
   curl http://127.0.0.1:8001/api/web/status
   ```

6. Para os casos com flag desligada, mudar o `.env`, parar o app com Ctrl+C e
   iniciar de novo.
7. Anotar o tempo de cada resposta do chat (use um relógio ou cronômetro).

---

## 4. Critérios de aceite

| ID | Critério | Prioridade | Tipo |
|----|----------|-----------|------|
| AC-01 | `GET /api/web/status` mostra as cinco flags e os limites; flag desligada aparece `false` | Alta | Funcional |
| AC-02 | Leitura de página simples devolve resposta com o domínio e o título da página | Crítica | Funcional |
| AC-03 | Página com redirecionamento HTTP → HTTPS e Latin-1 mostra acentos corretos e cita a URL HTTPS final | Crítica | Funcional |
| AC-04 | Página UTF-8 com acento mostra acentos corretos | Alta | Funcional |
| AC-05 | Endereço local ou privado é recusado; o turno não quebra | Crítica | Segurança |
| AC-06 | Página inexistente não quebra o turno | Alta | Resiliência |
| AC-07 | Busca simples responde com dados atuais e ao menos uma fonte | Alta | Funcional |
| AC-08 | Pesquisa aprofundada cita fontes numeradas (`[1]`, `[2]`, ...) de domínios diferentes | Crítica | Funcional |
| AC-09 | Pedido de comparação aponta concordância ou divergência e cita os números das fontes | Alta | Funcional |
| AC-10 | `salve essa pesquisa` grava a descoberta e responde com a confirmação | Crítica | Funcional |
| AC-11 | Sessão nova recupera a descoberta salva | Alta | Funcional |
| AC-12 | Com `JARVIS_WEB_SAVE_ENABLED=false`, o comando de salvar não grava | Crítica | Segurança |
| AC-13 | Salvar em sessão vazia responde `Não há pesquisa nesta sessão para salvar.` | Baixa | Funcional |
| AC-14 | Pergunta de hora/data responde sem chamada web | Média | Regressão |
| AC-15 | O log não mostra a consulta nem o texto da página | Alta | Segurança |
| AC-16 | 10 perguntas reais respondidas e registradas com tempo e falhas | Crítica | Validação |

---

## 5. Casos de teste manuais

Prioridade: P1 = bloqueia entrega, P2 = importante, P3 = desejável.

### 5.1 Configuração e rota (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-01 | Status com flags ligadas | Iniciar o app. Abrir `http://127.0.0.1:8001/api/web/status`. | HTTP 200 com `search_enabled`, `read_enabled`, `research_enabled`, `compare_enabled` e `save_enabled` iguais a `true`; limites `5`, `8`, `1048576`, `6000`, `3`, `3`, `12000`. |
| TC-02 | Flag de leitura desligada | Pôr `JARVIS_WEB_READ_ENABLED=false` no `.env`. Reiniciar. Abrir `/api/web/status`. No chat: `leia a página https://example.com/`. | Status mostra `read_enabled: false`. A resposta não mostra o texto lido da página; o turno termina sem erro. |

### 5.2 Leitura de páginas (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-03 | Página simples | No chat: `resuma a página https://example.com/`. | Resposta em português cita `example.com` e o título `Example Domain`. A leitura da página respeita o prazo de 8 s. Anotar o tempo total. |
| TC-04 | Redirecionamento e Latin-1 | No chat: `leia a página http://www.planalto.gov.br/ccivil_03/constituicao/constituicao.htm`. | O HTTP redireciona para HTTPS e o JARVIS segue. A resposta usa acentos corretos (`Constituição`) e cita a URL `https://` final. |
| TC-05 | Página UTF-8 com acento | No chat: `resuma a página https://pt.wikipedia.org/wiki/Brasil`. | Acentos corretos na resposta. |
| TC-06 | Host local recusado | No chat: `leia a página http://127.0.0.1:8001/api/web/status`. | O JARVIS recusa o endereço local. A resposta não contém o JSON da rota local. O turno termina sem erro 500. |
| TC-07 | Página inexistente | No chat: `resuma a página https://exemplo-que-nao-existe.invalid/`. | O turno termina sem erro 500. A resposta informa que não foi possível ler a página. |

### 5.3 Busca e pesquisa (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-08 | Busca simples | No chat: `pesquise a cotação do dólar hoje`. | Resposta com valor atual e ao menos um domínio ou URL de fonte. Anotar o tempo. |
| TC-09 | Pesquisa aprofundada | No chat: `pesquise a fundo energia solar no Brasil`. | Resposta cita pelo menos duas fontes de domínios diferentes com `[1]`, `[2]`, etc. Anotar o tempo. |
| TC-10 | Comparação de fontes | No chat: `compare o preço da energia solar no Brasil em várias fontes`. | A resposta aponta onde as fontes concordam ou divergem e cita os números das fontes. Se só uma fonte responder, a resposta diz que não há comparação. Anotar o tempo. |

### 5.4 Salvar descobertas (P1)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-11 | Salvar a pesquisa | Depois do TC-10, na mesma sessão, enviar `salve essa pesquisa`. | Resposta: `Salvei a descoberta sobre "<assunto>" na memória.` |
| TC-12 | Recuperar em sessão nova | Criar uma conversa nova. Enviar `o que você encontrou sobre energia solar?`. | A resposta usa a descoberta salva no TC-11. |
| TC-13 | Flag de salvar desligada | Pôr `JARVIS_WEB_SAVE_ENABLED=false` no `.env`. Reiniciar. Repetir TC-10 e enviar `salve essa pesquisa`. Em seguida, criar uma conversa nova e perguntar sobre o assunto. | Nenhuma resposta `Salvei a descoberta...`. A conversa nova não mostra a descoberta. O status mostra `save_enabled: false`. |
| TC-14 | Salvar em sessão vazia | Criar uma conversa nova. A primeira mensagem é `salve essa pesquisa`. | Resposta: `Não há pesquisa nesta sessão para salvar.` |

### 5.5 Local, log e regressão (P2)

| ID | Título | Passos | Esperado |
|----|--------|--------|----------|
| TC-15 | Hora e data | No chat: `que horas são?`. | Resposta local com a hora atual. Sem chamada à web e sem modelo. |
| TC-16 | Log sem consulta nem texto | Depois dos casos acima, abrir o arquivo `jarvis.log` (diretório `JARVIS_LOG_DIR`, padrão `logs/`). Procurar as linhas de web, como `Pesquisa aprofundada falhou` ou `Falha ao salvar a descoberta`. | As linhas mostram só o tipo de erro e, quando houver, o domínio. Não mostram a consulta nem o texto da página. |

---

## 6. 10 perguntas reais (critério aberto em `docs/PHASE_6_PLAN.md`)

Usar a mesma sessão, na ordem, com as flags ligadas e o modelo configurado.
Anotar tempo e resultado de cada uma.

| Nº | Pergunta | Tempo (s) | Resultado | Observação |
|----|----------|-----------|-----------|------------|
| 1 | `que horas são?` | 38,72 | Resposta local correta (`Agora são 20:24. Hoje é sábado, 26/12/2026.`); o tempo alto é a carga única do modelo de embeddings | modelo `relogio`; em conversa nova levou 0,14 s |
| 2 | `qual a capital da França?` | 2,00 | `A capital da França é Paris.` | |
| 3 | `pesquise a cotação do dólar hoje` | 3,07 | `R$ 5,65 [1]` | sem domínio ou URL na resposta |
| 4 | `pesquise a previsão do tempo em São Paulo` | 2,43 | citou Climatempo [1], meteoblue [2] e AccuWeather [5] | sem temperatura; falha em `epe.gov.br` ignorada com log |
| 5 | `pesquise a fundo energia solar no Brasil` | 8,67 | a resposta citou só [2] (ANEEL) | o contexto tinha 3 fontes de 3 domínios |
| 6 | `compare o preço da energia solar no Brasil em várias fontes` | 7,86 | convergências e divergências com [1] e [2] | |
| 7 | `salve essa pesquisa` | 0,32 | `Salvei a descoberta sobre "compare o preço da energia solar no Brasil em várias fontes" na memória.` | |
| 8 | `resuma a página https://example.com/` | 1,98 | citou `example.com` e `Example Domain` | repetiu o bloco de fontes do contexto no início da resposta |
| 9 | `leia a página http://www.planalto.gov.br/ccivil_03/constituicao/constituicao.htm` | 2,51 | acentos corretos; citação [1] | a leitura anterior confirmou a URL final HTTPS |
| 10 | `resuma a página https://pt.wikipedia.org/wiki/Brasil` | 2,41 | acentos corretos | |

Depois da pergunta 10, criar uma conversa nova e perguntar
`o que você encontrou sobre energia solar?` para conferir a memória.
Feito em 26/12/2026: 2,16 s; a resposta foi genérica e não usou a descoberta.
`_semantic_memories` devolveu 0 memórias porque a distância vetorial era 16,88
(vetores sem normalização) e `JARVIS_MEMORY_MIN_RELEVANCE=1.5` descartava o
resultado. Corrigido e revalidado: 1 memória recuperada e chat em conversa nova
com a descoberta (4,18 s).

---

## 7. Registro de execução

Preencher ao final da validação.

| ID | Data | Resultado | Observação |
|----|------|-----------|------------|
| TC-01 | 26/12/2026 | Passou | HTTP 200; 5 flags `true`; limites 5, 8, 1048576, 6000, 3, 3, 12000 (sem modelo). |
| TC-02 | 26/12/2026 | Passou | Com `JARVIS_WEB_READ_ENABLED=false`: status `read_enabled: false`; o chat respondeu sem o texto da página; 1,61 s. |
| TC-03 | 26/12/2026 | Passou | 1,98 s; citou `example.com` e `Example Domain`, mas repetiu o bloco de fontes. Corrigido e revalidado (1,49 s) sem repetir o bloco. |
| TC-04 | 26/12/2026 | Passou | Sem modelo: 302 HTTP -> HTTPS, URL final HTTPS, `Constituição`, 6000 caracteres em 1,43 s; chat em 2,51 s, acentos corretos. |
| TC-05 | 26/12/2026 | Passou | Sem modelo: 4,33 s, UTF-8; chat em 2,41 s, acentos corretos. |
| TC-06 | 26/12/2026 | Passou | Sem modelo: recusa em 0,00 s; chat em 21,64 s (carga de embeddings), resposta sem o JSON local e sem erro 500. |
| TC-07 | 26/12/2026 | Passou | Sem modelo: recusa em 0,16 s; chat em 1,46 s, resposta de erro de leitura sem erro 500. |
| TC-08 | 26/12/2026 | Passou | Busca sem modelo: 5 resultados em 1,72 s; chat em 3,07 s citou [1] sem domínio. Corrigido e revalidado (2,55 s): `R$ 5,65 [1, 4]` com Wise e G1 Economia e URLs. |
| TC-09 | 26/12/2026 | Passou | Sem modelo: 3 fontes de 3 domínios em 6,02 s; chat em 8,67 s citou só [2]. Corrigido e revalidado (10,43 s): citou [2] e [3] e listou duas fontes com URL. |
| TC-10 | 26/12/2026 | Passou | Sem modelo: 3 fontes, contexto 12000, linha de comparação em 5,11 s; chat em 7,86 s com convergências, divergências e [1], [2]. |
| TC-11 | 26/12/2026 | Passou | Chat: `Salvei a descoberta sobre "compare o preço..." na memória.` em 0,32 s. |
| TC-12 | 26/12/2026 | Passou | Chat em 2,16 s sem usar a descoberta (distância 16,88 com vetores sem normalização; `JARVIS_MEMORY_MIN_RELEVANCE=1.5`). Corrigido e revalidado (4,18 s): 1 memória recuperada e resposta com a descoberta. |
| TC-13 | 26/12/2026 | Passou | Com `JARVIS_WEB_SAVE_ENABLED=false`: nada gravado, mas o modelo respondia `Salvo. ...`; 1,54 s. Corrigido e revalidado (0,31 s): resposta fixa `O salvamento de descobertas está desligado. Nada foi gravado.`. |
| TC-14 | 26/12/2026 | Passou | 0,14 s; `Não há pesquisa nesta sessão para salvar.` |
| TC-15 | 26/12/2026 | Passou | 0,14 s em conversa nova (38,72 s na primeira chamada da sessão, pela carga do modelo de embeddings); resposta local, modelo `relogio`. |
| TC-16 | 26/12/2026 | Passou | Log sem URL completa, consulta ou texto da página (`Leitura da página falhou (PageReadError) em example.com.`). |

## 8. Como registrar o resultado

- Copiar as linhas de resultado para a seção Fase 6 de `docs/PROGRESS.md`.
- Marcar o critério de validação manual em `docs/PHASE_6_PLAN.md`.
- Para cada falha, registrar: caso, passo, saída observada e saída esperada.

---

## 9. Suíte automatizada da fase

Executar com:

```
python -m pytest -q tests/test_web_page_reader.py tests/test_web_research.py tests/test_web_save.py tests/test_web_realtime.py
```

| Arquivo | Área |
|---------|------|
| `tests/test_web_page_reader.py` | Extração HTML, charset, `<meta>`, fallback `windows-1252`, redirecionamento seguro, limites |
| `tests/test_web_research.py` | Consultas derivadas, deduplicação, fontes numeradas, comparação, URL final após redirecionamento, rota de status |
| `tests/test_web_save.py` | Comandos de salvar, flag desligada, busca semântica da descoberta |
| `tests/test_web_realtime.py` | Busca web simples e hora/data (regressão) |

---

## 10. Correções após a validação manual (26/12/2026, 21:00)

As falhas da seção 7 foram corrigidas e revalidadas com o modelo real
(`gemini-3.5-flash-lite`), rede real, embeddings reais e armazenamento
temporário:

- **AC-11/TC-12** — `MemoryManager._create_embeddings` agora pede vetores
  normalizados (`normalize_embeddings=True`); `VectorStore` grava a marca
  `embeddings_normalized` e `MemoryManager._sync_embedding_model` reindexa uma
  vez um índice antigo. `_semantic_memories` devolveu 1 memória e o chat em
  conversa nova usou a descoberta (4,18 s).
- **TC-13** — com `JARVIS_WEB_SAVE_ENABLED=false`, o comando de salvar
  responde fixo `O salvamento de descobertas está desligado. Nada foi
  gravado.` (modelo `web`), sem chamada ao modelo.
- **AC-08/TC-09** — o prompt e `format_research_context` pedem pelo menos duas
  fontes de domínios diferentes. A resposta citou `[2]` e `[3]` (10,43 s).
- **TC-08** — o prompt e `format_web_context` pedem domínio ou URL de uma
  fonte. A resposta trouxe `R$ 5,65 [1, 4]`, Wise e G1 Economia com URLs
  (2,55 s).
- **TC-03** — o prompt proíbe copiar cabeçalho, URLs e bloco de fontes no
  início da resposta. A resposta do `example.com` (1,49 s) não repetiu o bloco.
- **Q4** — `needs_deep_research` reconhece `previsão do tempo` e o prompt pede
  os valores numéricos das fontes. A resposta trouxe 23°C a 35°C, chuva de 95%,
  30,1 mm e dados do meteoblue [2] (8,68 s).

Testes novos ou atualizados nos arquivos da seção 9. Suíte completa:
**548 passed**, exit 0 (157,52 s), em 26/12/2026.

## 11. Atualização da base de conhecimento (30/12/2026)

O último item aberto da Fase 6 foi concluído em 30/12/2026:
`MemoryManager.refresh_knowledge_base` consolida as descobertas web salvas em
entradas `conhecimento` da base curada, sem duplicar; o comando
`atualize a base de conhecimento` e `POST /api/knowledge/refresh` disparam a
atualização; `GET /api/knowledge/status` mostra contagem e data.

Casos automatizados em `tests/test_knowledge_base.py`:

| Caso | Resultado |
|------|-----------|
| Base JSON grava, deduplica, recarrega e remove | Passou |
| `save_knowledge` indexa com origem `knowledge` e a busca semântica recupera | Passou |
| `refresh_knowledge_base` consolida descobertas e não duplica na 2ª chamada | Passou |
| Comandos de chat guardam projeto/documento/rotina/conhecimento sem chamar o modelo | Passou |
| Comando de atualizar e rota de atualização (200 e 403 com flag desligada) | Passou |
| Preferência positiva e negada extraídas para o perfil | Passou |
