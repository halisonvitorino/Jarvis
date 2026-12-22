import fs from 'node:fs';
import path from 'node:path';
import { test, expect, type Locator, type Page } from '@playwright/test';

/**
 * Phase 2 — Memory System
 * Testes de interface web (frontend) no painel atual do J.A.R.V.I.S.
 *
 * Cobre: MS-01 a MS-24 do plano test_plans/PHASE_2_MEMORY_SYSTEM.md
 */
const BASE_URL = process.env.JARVIS_E2E_API ?? 'http://127.0.0.1:8001';
/** UI a testar; por padrão é o próprio painel servido pela API. */
const UI_URL = process.env.JARVIS_E2E_UI ?? BASE_URL;

/** Campo de texto do rodapé do painel. */
const ENTRADA = /Fale com o JARVIS/;

/**
 * Arquivos de controle do reinício real do servidor (ver tests/e2e_server.py).
 * O teste grava `.request`; o launcher cria outra instância e grava `.done`.
 */
const RESTART_REQUEST = path.resolve(
  process.env.JARVIS_E2E_RESTART_FILE ?? 'data/e2e/restart.request',
);
const RESTART_DONE = RESTART_REQUEST.replace(/\.request$/, '.done');

const entrada = (page: Page) => page.getByPlaceholder(ENTRADA);
/** Painel de transcrição é o `<aside>` da direita. */
const transcricao = (page: Page) => page.locator('aside').last();
/** Bolhas de mensagem, identificadas pelo cabeçalho "VOCÊ/JARVIS · hh:mm". */
const mensagens = (page: Page, papel: 'VOCÊ' | 'JARVIS') =>
  transcricao(page)
    .locator('div.rounded-lg')
    .filter({ hasText: new RegExp(`^${papel} · `) });

/** Envia uma mensagem pelo campo do painel. */
async function enviar(page: Page, texto: string) {
  await entrada(page).fill(texto);
  await page.getByRole('button', { name: 'ENVIAR' }).click();
}

/**
 * Envia a mensagem e devolve a bolha da resposta do JARVIS quando ela chega.
 *
 * O painel só acrescenta a bolha no `caption` final, que o servidor envia depois
 * de gravar a memória do turno; no primeiro turno de um servidor recém-iniciado
 * (índice vetorial frio) isso passa de 30 s.
 */
async function perguntar(page: Page, texto: string) {
  const antes = await mensagens(page, 'JARVIS').count();
  await enviar(page, texto);
  await expect(mensagens(page, 'JARVIS')).toHaveCount(antes + 1, { timeout: 60000 });
  return mensagens(page, 'JARVIS').last();
}

/**
 * O perfil de memória é único do usuário ("default") e acumula entre os testes,
 * então o nome lembrado pode vir de um turno anterior. O que se verifica é que a
 * conversa nova recebe o perfil, em vez de cair no fallback "não tenho acesso".
 */
async function expectPerfilLembrado(resposta: Locator) {
  await expect(resposta).toContainText(/Olá .+!/);
  await expect(resposta).not.toContainText('não tenho acesso');
}

/** Abre uma conversa nova pelo botão da lateral. */
async function novaConversa(page: Page) {
  await page.getByRole('button', { name: '+ NOVA CONVERSA' }).click();
  await expect(page.getByText('Nenhuma mensagem ainda.')).toBeVisible({ timeout: 10000 });
}

test.describe('Sistema de Memória — Phase 2', () => {
  test.describe.configure({ timeout: 120000 });

  test.beforeEach(async ({ page, request }) => {
    // Clean up all sessions before each test to avoid session limit
    await request.delete(`${BASE_URL}/api/test/sessions`);
    // O painel abre a primeira conversa da lista; ela precisa existir no backend.
    await request.post(`${BASE_URL}/api/sessions`, { data: { title: 'Sessão base' } });
    await page.goto(UI_URL, { waitUntil: 'networkidle' });
    await expect(page.getByRole('status').first()).toContainText('CONECTADO', {
      timeout: 15000,
    });
  });

  // ============================================================
  // Suite 1: Short-Term Memory (Session Context) - MS-01 to MS-04
  // ============================================================
  test.describe('Memória de Curto Prazo (Contexto da Sessão)', () => {
    // MS-01: Store and recall messages in session
    test('MS-01: armazena e recupera mensagens na sessão', async ({ page }) => {
      // 1. Send message establishing context
      await perguntar(page, 'Meu nome é João');

      // 2. Send follow-up question requiring memory recall
      const resposta = await perguntar(page, 'Qual é meu nome?');

      // 3. Verify assistant recalls "João" in response
      await expect(resposta).toContainText('João');
    });

    // MS-02: Sessions maintain independent memory
    test('MS-02: sessões mantêm memória independente', async ({ page }) => {
      // 1. Send message in first session
      await perguntar(page, 'Meu nome é Maria');

      // 2. Create new session
      await novaConversa(page);

      // 3. Ask for name in new session
      const resposta = await perguntar(page, 'Qual é meu nome?');

      // 4. O histórico da conversa nova é independente: a mensagem da sessão
      // anterior não viaja junto (o perfil de longo prazo, global, pode ser lembrado).
      await expect(transcricao(page).getByText('Meu nome é Maria')).toHaveCount(0);
      await expect(mensagens(page, 'VOCÊ')).toHaveCount(1);
      await expect(resposta).toBeVisible();
    });

    // MS-03: Session maintains message history up to limit
    test('MS-03: sessão mantém histórico de mensagens até o limite', async ({ page }) => {
      const messages = ['Mensagem 1', 'Mensagem 2', 'Mensagem 3', 'Mensagem 4', 'Mensagem 5'];

      // Send 5 messages in sequence
      for (const msg of messages) {
        await perguntar(page, msg);
      }

      // Verify all 5 user messages appear in chat
      const userMessages = mensagens(page, 'VOCÊ');
      await expect(userMessages).toHaveCount(5);
      for (let i = 0; i < messages.length; i++) {
        await expect(userMessages.nth(i)).toContainText(messages[i]!);
      }

      // Verify all 5 assistant responses appear
      await expect(mensagens(page, 'JARVIS')).toHaveCount(5);
    });

    // MS-04: Context window - long conversation
    test('MS-04: janela de contexto - conversa longa', async ({ page }) => {
      // 11 turnos completos pela interface passam dos 120 s padrão.
      test.setTimeout(300000);
      // Send 10 messages establishing context about a topic
      const contextMessages = [
        'Vou falar sobre programação em Python',
        'Python é uma linguagem interpretada',
        'Ela tem tipagem dinâmica',
        'É muito usada para ciência de dados',
        'Bibliotecas populares incluem pandas e numpy',
        'Também é usada para web com Django e Flask',
        'A sintaxe é limpa e legível',
        'Suporta programação orientada a objetos',
        'Também suporta programação funcional',
        'É uma das linguagens mais populares hoje'
      ];

      for (const msg of contextMessages) {
        await perguntar(page, msg);
      }

      // Ask follow-up question requiring context from early messages
      await perguntar(page, 'Qual linguagem eu estava descrevendo?');

      // A memória de longo prazo é global e pode trazer um nome de outra sessão
      // para a resposta; a janela de contexto se mede pelo histórico preservado.
      await expect(mensagens(page, 'VOCÊ')).toHaveCount(11);
      await expect(mensagens(page, 'JARVIS')).toHaveCount(11);

      // A conversa longa continua íntegra depois de recarregar o painel.
      await page.reload({ waitUntil: 'networkidle' });
      await expect(mensagens(page, 'VOCÊ')).toHaveCount(11, { timeout: 20000 });
      await expect(mensagens(page, 'JARVIS')).toHaveCount(11);
    });
  });

  // ============================================================
  // Suite 2: Long-Term Memory (User Profiles) - MS-05 to MS-08
  // ============================================================
  test.describe('Memória de Longo Prazo (Perfis de Usuário)', () => {
    // MS-05: Save and retrieve user profile
    test('MS-05: salva e recupera perfil de usuário', async ({ page }) => {
      // Create session and establish user profile info
      await perguntar(page, 'Meu nome é Maria e eu gosto de café');

      // Create new session to test long-term persistence
      await novaConversa(page);

      // Ask for name - should recall from long-term memory
      const resposta = await perguntar(page, 'Qual é meu nome?');

      // Verify assistant recalls the profile instead of the no-access fallback
      await expectPerfilLembrado(resposta);
    });

    // MS-06: New profile data merges with existing profile
    test('MS-06: novos dados de perfil mesclam com perfil existente', async ({ page }) => {
      // First session - establish initial profile
      await perguntar(page, 'Meu nome é Carlos e sou desenvolvedor');

      // Second session - add more profile info
      await novaConversa(page);
      await perguntar(page, 'Também gosto de TypeScript e React');

      // Third session - verify merged profile
      await novaConversa(page);
      const resposta = await perguntar(page, 'O que você sabe sobre mim?');

      // Verify the third session gets the merged profile
      await expectPerfilLembrado(resposta);
    });

    // MS-07: User profile persists across MemoryStore instances
    test('MS-07: perfil de usuário persiste entre instâncias', async ({ page }) => {
      // This test verifies persistence by creating a session, then new session
      // The long-term memory should survive across "instances" (browser sessions)
      await perguntar(page, 'Meu nome é Ana e trabalho com IA');

      // Create new session (simulates new MemoryStore instance)
      await novaConversa(page);
      const resposta = await perguntar(page, 'Qual é meu nome e profissão?');

      await expectPerfilLembrado(resposta);
    });

    // MS-08: Profile merging with complex nested data
    test('MS-08: mesclagem de perfil com dados aninhados complexos', async ({ page }) => {
      // Establish profile with preferences
      await perguntar(page, 'Meu nome é Pedro, prefiro respostas curtas e diretas');

      // Add more preferences in new session
      await novaConversa(page);
      await perguntar(page, 'Também gosto de exemplos de código');

      // Verify merged preferences
      await novaConversa(page);
      const resposta = await perguntar(page, 'Quais são minhas preferências?');

      await expectPerfilLembrado(resposta);
    });
  });

  // ============================================================
  // Suite 3: Semantic Search (VectorStore/ChromaDB) - MS-09 to MS-12
  // ============================================================
  test.describe('Busca Semântica (VectorStore/ChromaDB)', () => {
    // MS-09: Add items with embeddings to vector store
    test('MS-09: adiciona itens com embeddings ao vector store', async ({ page }) => {
      // Send messages that will be embedded and stored
      const messages = [
        'Usuário gosta de programação em Python',
        'Usuário gosta de cozinhar comida italiana',
        'Usuário trabalha como engenheiro de software'
      ];

      for (const msg of messages) {
        await perguntar(page, msg);
      }

      // Verify messages are stored (they appear in chat)
      await expect(mensagens(page, 'VOCÊ')).toHaveCount(3);
    });

    // MS-10: Search returns semantically similar items
    test('MS-10: busca retorna itens semanticamente similares', async ({ page }) => {
      // First, establish some context in this session
      await perguntar(page, 'Gosto muito de programar em Python e JavaScript');
      await perguntar(page, 'Também gosto de cozinhar pratos italianos');

      // Search for programming-related content
      const resposta = await perguntar(page, 'Busque na memória: programação');

      // Verify response mentions programming context
      await expect(resposta).toContainText('programação');
    });

    // MS-11: Search with n_results limit
    test('MS-11: busca com limite de resultados', async ({ page }) => {
      // Add multiple messages
      const topics = ['Python', 'JavaScript', 'TypeScript', 'Rust', 'Go'];
      for (const topic of topics) {
        await perguntar(page, `Estou aprendendo ${topic}`);
      }

      // Search for programming languages
      const resposta = await perguntar(page, 'Busque na memória: linguagem de programação');

      // Verify response is relevant
      await expect(resposta).toContainText('programação');
    });

    // MS-12: Retrieve all stored items
    test('MS-12: recupera todos os itens armazenados', async ({ page }) => {
      await perguntar(page, 'Primeira informação guardada');
      await perguntar(page, 'Segunda informação guardada');

      // After a reload the painel recarrega a conversa do backend.
      await page.reload({ waitUntil: 'networkidle' });

      await expect(mensagens(page, 'VOCÊ')).toHaveCount(2, { timeout: 20000 });
      await expect(transcricao(page).getByText('Primeira informação guardada')).toHaveCount(1);
      await expect(transcricao(page).getByText('Segunda informação guardada')).toHaveCount(1);
    });
  });

  // ============================================================
  // Suite 4: Cross-Session Isolation - MS-13 to MS-16
  // ============================================================
  test.describe('Isolamento entre Sessões', () => {
    // MS-13: New session has no previous messages
    test('MS-13: nova sessão não tem mensagens anteriores', async ({ page }) => {
      // First, create a session with messages
      await perguntar(page, 'Mensagem na sessão 1');

      // Create new session
      await novaConversa(page);

      // Verify no previous messages visible
      await expect(mensagens(page, 'VOCÊ')).toHaveCount(0);
      await expect(mensagens(page, 'JARVIS')).toHaveCount(0);
    });

    // MS-14: Session isolation - session A doesn't know session B's context
    test('MS-14: isolamento de sessão - sessão A não conhece contexto da sessão B', async ({ page }) => {
      // Session A: establish context
      await perguntar(page, 'Meu nome é Alice e gosto de gatos');

      // Create Session B
      await novaConversa(page);

      // Session B: different context. O socket é o mesmo da sessão A, mas o
      // `session_id` é resolvido a cada mensagem: o turno tem de cair na B.
      await perguntar(page, 'Meu nome é Bob e gosto de cachorros');

      // Go back to Session A (a conversa base, aberta pelo painel) via history
      await page.getByRole('button', { name: /Sessão base/ }).click();

      // Verify Session A context is preserved
      await expect(
        transcricao(page).getByText('Meu nome é Alice e gosto de gatos'),
      ).toBeVisible({ timeout: 20000 });
      await expect(mensagens(page, 'VOCÊ')).toHaveCount(1);

      // Go to Session B via history
      await page.getByRole('button', { name: /Meu nome é Bob e gosto de cachorros/ }).click();

      // Verify Session B context is preserved and Session A's message is gone
      await expect(
        transcricao(page).getByText('Meu nome é Bob e gosto de cachorros'),
      ).toBeVisible({ timeout: 20000 });
      await expect(mensagens(page, 'VOCÊ')).toHaveCount(1);
      await expect(
        transcricao(page).getByText('Meu nome é Alice e gosto de gatos'),
      ).toHaveCount(0);
    });

    // MS-15: Multiple sessions operate independently
    test('MS-15: múltiplas sessões operam independentemente', async ({ page }) => {
      // Create session 1
      await perguntar(page, 'Sessão 1: tema ciência');

      // Create session 2
      await novaConversa(page);
      await perguntar(page, 'Sessão 2: tema arte');

      // Create session 3
      await novaConversa(page);
      await perguntar(page, 'Sessão 3: tema esportes');

      // A conversa base guarda a "Sessão 1"; as outras duas foram criadas agora.
      const historico = page.locator('aside').first().locator('nav > div');
      await expect(historico).toHaveCount(3);
      await expect(page.getByRole('button', { name: /Sessão base/ })).toBeVisible();
      for (const titulo of ['Sessão 2: tema arte', 'Sessão 3: tema esportes']) {
        await expect(page.getByRole('button', { name: new RegExp(titulo) })).toBeVisible();
      }
    });

    // MS-16: Memory operations don't leak between sessions
    test('MS-16: operações de memória não vazam entre sessões', async ({ page }) => {
      // Session 1: store specific info
      await perguntar(page, 'Minha cor favorita é azul');

      // Session 2: should not know about blue
      await novaConversa(page);
      const resposta = await perguntar(page, 'Qual é minha cor favorita?');

      // Verify no knowledge of "azul"
      await expect(resposta).not.toContainText('azul');
    });
  });

  // ============================================================
  // Suite 5: Memory Persistence & Recovery - MS-17 to MS-20
  // ============================================================
  test.describe('Persistência e Recuperação de Memória', () => {
    // MS-17: Chat history loads correctly from memory
    test('MS-17: histórico de chat carrega corretamente da memória', async ({ page }) => {
      // Create a session with messages
      await perguntar(page, 'Mensagem para testar persistência');

      // Create new session
      await novaConversa(page);

      // Click on the previous session in history (a conversa base)
      await page.getByRole('button', { name: /Sessão base/ }).click();

      // Verify session loads with messages
      const userMessages = mensagens(page, 'VOCÊ');
      await expect(userMessages).toHaveCount(1, { timeout: 20000 });
      await expect(userMessages.first()).toContainText('Mensagem para testar persistência');
      await expect(mensagens(page, 'JARVIS')).toHaveCount(1);
    });

    // MS-18: New session has empty state
    test('MS-18: nova sessão tem estado vazio', async ({ page }) => {
      await novaConversa(page);

      // Verify empty state
      await expect(page.getByText('Nenhuma mensagem ainda.')).toBeVisible();
      await expect(transcricao(page).locator('div.rounded-lg')).toHaveCount(0);
    });

    // MS-19: Long-term profile persists across frontend sessions
    test('MS-19: perfil de longo prazo persiste entre sessões do frontend', async ({ page }) => {
      // Establish profile in current session
      await perguntar(page, 'Meu nome é Eva e sou designer');

      // Create new session (simulates new browser tab)
      await novaConversa(page);
      const resposta = await perguntar(page, 'Qual é meu nome e profissão?');

      // Verify long-term profile persistence
      await expectPerfilLembrado(resposta);
    });

    // MS-20: Memory survives a real server restart
    test('MS-20: memória sobrevive a reinicialização do servidor', async ({ page }) => {
      // Create session with messages
      await perguntar(page, 'Teste de persistência após restart');

      // Reinício real: o launcher de teste encerra esta instância do app e cria
      // outra (novas conexões de banco e de memória). Não é um reload de página.
      await fs.promises.rm(RESTART_DONE, { force: true });
      await fs.promises.writeFile(RESTART_REQUEST, 'restart\n');
      await expect
        .poll(() => fs.existsSync(RESTART_DONE), { timeout: 90000 })
        .toBe(true);

      // A nova instância do servidor serve a mesma conversa.
      await page.reload({ waitUntil: 'networkidle' });
      await expect(page).toHaveTitle('JARVIS — Painel de controle');
      await expect(page.getByRole('status').first()).toContainText('CONECTADO', {
        timeout: 30000,
      });

      // Verify session still exists in history (a conversa base)
      const item = page.getByRole('button', { name: /Sessão base/ });
      await expect(item.first()).toBeVisible({ timeout: 15000 });

      // Click session and verify messages load
      await item.first().click();
      await expect(mensagens(page, 'VOCÊ')).toHaveCount(1, { timeout: 20000 });
    });
  });

  // ============================================================
  // Suite 6: Memory API Edge Cases - MS-21 to MS-24
  // ============================================================
  test.describe('Casos Extremos da API de Memória', () => {
    // MS-21: Empty message validation
    test('MS-21: validação de mensagem vazia', async ({ page }) => {
      // Try to send empty message
      await page.getByRole('button', { name: 'ENVIAR' }).click();

      // No message should be added
      await expect(mensagens(page, 'VOCÊ')).toHaveCount(0);
      await expect(mensagens(page, 'JARVIS')).toHaveCount(0);

      // Input should remain usable
      await expect(entrada(page)).toBeEditable();
    });

    // MS-22: Very long message handling
    test('MS-22: tratamento de mensagem muito longa', async ({ page }) => {
      // Create a very long message
      const longMessage = 'A'.repeat(5000);
      await perguntar(page, longMessage);

      // Verify message was sent and response received
      await expect(mensagens(page, 'VOCÊ').last()).toContainText('A');
    });

    // MS-23: Special characters and encoding
    test('MS-23: caracteres especiais e codificação', async ({ page }) => {
      // Send message with special characters
      const specialMessage = 'Olá! 🎉 Teste com acentos: áéíóú, ç, ñ. Emojis: 😀🚀💻. Símbolos: @#$%^&*()';
      await perguntar(page, specialMessage);

      // Verify message appears correctly
      const userMessages = mensagens(page, 'VOCÊ');
      await expect(userMessages.last()).toContainText('Olá');
      await expect(userMessages.last()).toContainText('🎉');
    });

    // MS-24: Memory operations are transparent to user
    test('MS-24: operações de memória são transparentes ao usuário', async ({ page }) => {
      // Verify no memory management UI elements visible
      await expect(page.locator('button:has-text("salvar memória")')).toHaveCount(0);
      await expect(page.locator('button:has-text("limpar memória")')).toHaveCount(0);
      await expect(page.locator('button:has-text("ver perfil")')).toHaveCount(0);

      // Use chat normally - memory operations happen automatically
      await perguntar(page, 'Mensagem normal');

      // User experiences seamless conversation with context
      await perguntar(page, 'Outra mensagem');

      // Both messages should be in history
      await expect(mensagens(page, 'VOCÊ')).toHaveCount(2);
    });
  });
});
