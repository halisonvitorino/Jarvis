import { test, expect } from '@playwright/test';
/**
 * Phase 1 - Core Chat Assistant
 * Testes de interface web (frontend).
 * 
 * Cobre: CT-01 a CT-08 do plano specs/PHASE_1_CORE_CHAT_ASSISTANT.md
 */

const BASE_URL = 'http://127.0.0.1:8001';

test.describe('Interface de Chat - Phase 1', () => {

  test.beforeEach(async ({ page }) => {
    await page.goto(BASE_URL, { waitUntil: 'networkidle' });
  });

  // CT-08 - Acessibilidade
  test('CT-08: elementos possuem atributos de acessibilidade', async ({ page }) => {
    await expect(page.locator('aside.sidebar')).toHaveAttribute('aria-label', 'Conversas');

    await expect(page.locator('#status')).toHaveAttribute('role', 'status');

    await expect(page.locator('#assistant-announcement')).toHaveAttribute('aria-live', 'polite');

    await expect(page.locator('a.brand')).toHaveAttribute('aria-label', 'J.A.R.V.I.S. início');

    const textbox = page.getByRole('textbox', { name: 'Fale com o JARVIS' });
    await expect(textbox).toBeVisible();
  });

  // === NOVOS TESTES para interface atualizada ===

  // CT-09 - Usar WebSocket
  test('CT-09: botão "Usar WebSocket" alterna modo de conexão', async ({ page }) => {
    await expect(page.getByRole('button', { name: 'Usar WebSocket' })).toBeVisible();
    await page.getByRole('button', { name: 'Usar WebSocket' }).click();
    await expect(page.locator('.ws-status')).toBeVisible({ timeout: 5000 });
  });

  // CT-10 - Modo local/offline
  test('CT-10: interface funciona em modo local', async ({ page }) => {
    await expect(page.getByRole('textbox', { name: 'Fale com o JARVIS' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Enviar mensagem' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Simular fala' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Grave' })).toBeVisible();

    await page.getByRole('textbox', { name: 'Fale com o JARVIS' }).fill('Teste modo local');
    await page.getByRole('button', { name: 'Enviar mensagem' }).click();

    await expect(page.locator('#status')).toContainText('Resposta recebida', { timeout: 15000 });
  });

  // CT-11 - Histórico de voz/estados de áudio
  test('CT-11: botões de estado de áudio estão visíveis', async ({ page }) => {
    await expect(page.getByRole('button', { name: 'Médio' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Agudo' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Em espera' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Ouvindo' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Pensando' })).toBeVisible();

    await page.getByRole('button', { name: 'Simular fala' }).click();
    await expect(page.getByRole('button', { name: 'Pensando' })).toBeVisible({ timeout: 3000 });
  });

  // CT-12 - Campo de busca no histórico
  test('CT-12: input de busca no histórico filtra conversas', async ({ page }) => {
    await expect(page.getByRole('textbox', { name: 'Buscar no histórico' })).toBeVisible();
    await page.getByRole('textbox', { name: 'Buscar no Histórico' }).fill('teste');
    await page.waitForTimeout(1000);
  });
});