import { test, expect, type Page } from '@playwright/test';
/**
 * Phase 1 - Core Chat Assistant
 * Testes de interface web (frontend) no painel atual do J.A.R.V.I.S.
 *
 * Cobre: CT-08 a CT-12 do plano specs/PHASE_1_CORE_CHAT_ASSISTANT.md
 */

const BASE_URL = process.env.JARVIS_E2E_API ?? 'http://127.0.0.1:8001';
/** UI a testar; por padrão é o próprio painel servido pela API. */
const UI_URL = process.env.JARVIS_E2E_UI ?? BASE_URL;

/** Campo de texto do rodapé do painel. */
const ENTRADA = /Fale com o JARVIS/;

const entrada = (page: Page) => page.getByPlaceholder(ENTRADA);
/** Painel de transcrição é o `<aside>` da direita. */
const transcricao = (page: Page) => page.locator('aside').last();
/** Bolhas de mensagem, identificadas pelo cabeçalho "VOCÊ/JARVIS · hh:mm". */
const mensagens = (page: Page, papel: 'VOCÊ' | 'JARVIS') =>
  transcricao(page)
    .locator('div.rounded-lg')
    .filter({ hasText: new RegExp(`^${papel} · `) });

test.describe('Interface de Chat - Phase 1', () => {
  test.beforeEach(async ({ request, page }) => {
    await request.delete(`${BASE_URL}/api/test/sessions`);
    // O painel abre a primeira conversa da lista; ela precisa existir no backend.
    await request.post(`${BASE_URL}/api/sessions`, { data: { title: 'Sessão base' } });
    await page.goto(UI_URL, { waitUntil: 'networkidle' });
  });

  // CT-08 - Acessibilidade
  test('CT-08: painel expõe status e entrada acessíveis', async ({ page }) => {
    const status = page.getByRole('status').first();
    await expect(status).toBeVisible();
    await expect(status).toHaveAttribute('aria-live', 'polite');

    await expect(page.locator('aside')).toHaveCount(2);
    await expect(transcricao(page).getByText('TRANSCRIÇÃO')).toBeVisible();

    await expect(entrada(page)).toBeVisible();
    await expect(entrada(page)).toBeEditable();
    await expect(page.getByRole('button', { name: 'ENVIAR' })).toBeVisible();
  });

  // CT-09 - Alternar entre WebSocket e simulação
  test('CT-09: botão alterna entre simulação e WebSocket', async ({ page }) => {
    await expect(page.getByRole('button', { name: 'Usar simulação' })).toBeVisible();
    await page.getByRole('button', { name: 'Usar simulação' }).click();

    await expect(page.getByText('SIMULAÇÃO').first()).toBeVisible({ timeout: 5000 });
    await expect(page.getByRole('button', { name: 'Usar WebSocket' })).toBeVisible();

    await page.getByRole('button', { name: 'Usar WebSocket' }).click();
    await expect(page.getByRole('button', { name: 'Usar simulação' })).toBeVisible();
    await expect(page.getByRole('status').first()).toContainText('CONECTADO', {
      timeout: 10000,
    });
  });

  // CT-10 - Modo local/offline
  test('CT-10: interface funciona em modo local', async ({ page }) => {
    await page.getByRole('button', { name: 'Usar simulação' }).click();
    await expect(page.getByRole('button', { name: 'Simular fala' })).toBeVisible();
    await expect(entrada(page)).toBeVisible();
    await expect(page.getByRole('button', { name: 'ENVIAR' })).toBeVisible();

    const antes = await mensagens(page, 'JARVIS').count();
    await entrada(page).fill('Teste modo local');
    await page.getByRole('button', { name: 'ENVIAR' }).click();

    // No modo local a resposta é gerada pelo próprio painel, sem backend.
    await expect(transcricao(page).getByText('Teste modo local')).toHaveCount(1);
    await expect(mensagens(page, 'JARVIS')).toHaveCount(antes + 1, { timeout: 10000 });
  });

  // CT-11 - Estados de áudio e tom da voz simulada
  test('CT-11: botões de estado de áudio estão visíveis', async ({ page }) => {
    await page.getByRole('button', { name: 'Usar simulação' }).click();

    for (const botao of ['Grave', 'Médio', 'Agudo']) {
      await expect(page.getByRole('button', { name: botao })).toBeVisible();
    }
    for (const botao of ['Em espera', 'Ouvindo', 'Pensando']) {
      await expect(page.getByRole('button', { name: botao })).toBeVisible();
    }

    // Troca de tom é refletida no estado pressionado.
    await page.getByRole('button', { name: 'Agudo' }).click();
    await expect(page.getByRole('button', { name: 'Agudo' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await expect(page.getByRole('button', { name: 'Médio' })).toHaveAttribute(
      'aria-pressed',
      'false',
    );

    const antes = await mensagens(page, 'JARVIS').count();
    await page.getByRole('button', { name: 'Simular fala' }).click();
    await expect(page.getByText('FALANDO').first()).toBeVisible({ timeout: 3000 });
    await expect(mensagens(page, 'JARVIS')).toHaveCount(antes + 1, { timeout: 5000 });
  });

  // CT-12 - Campo de busca no histórico
  test('CT-12: input de busca no histórico filtra conversas', async ({ page }) => {
    const busca = page.getByPlaceholder(/Buscar no histórico/);
    const item = page.getByRole('button', { name: /Sessão base/ });

    await expect(busca).toBeVisible();
    await expect(item).toBeVisible();

    await busca.fill('base');
    await expect(item).toBeVisible();

    await busca.fill('não existe');
    await expect(item).toHaveCount(0);

    await busca.fill('');
    await expect(item).toBeVisible();
  });
});
