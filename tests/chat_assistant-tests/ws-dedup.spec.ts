import { test, expect } from '@playwright/test';

/**
 * Chat via WebSocket na interface atual (painel J.A.R.V.I.S.).
 *
 * Cobre o caminho que a redesenho da UI mudou:
 * - mensagem otimista + eco `transcript` com o mesmo `client_id` não duplica;
 * - resposta do assistente aparece uma única vez;
 * - histórico persiste no backend e recarrega pelo GET /api/sessions/{id};
 * - a captura de tela existe na barra, sem quebrar o envio de texto.
 */

const BASE_URL = process.env.JARVIS_E2E_API ?? 'http://127.0.0.1:8001';
/** UI a testar; por padrão é o próprio painel servido pela API. */
const UI_URL = process.env.JARVIS_E2E_UI ?? BASE_URL;
const INPUT = 'Fale com o JARVIS…';

test.describe('Chat WebSocket — painel atual', () => {
  // O painel anima (orb + relógio de 1 s), o que deixa as ações ~4 s mais lentas.
  test.describe.configure({ timeout: 60000 });

  test.beforeEach(async ({ request, page }) => {
    await request.delete(`${BASE_URL}/api/test/sessions`);
    // O painel abre a primeira conversa da lista; ela precisa existir no backend.
    await request.post(`${BASE_URL}/api/sessions`, { data: { title: 'Sessão base' } });
    await page.goto(UI_URL, { waitUntil: 'networkidle' });
    await expect(page.getByRole('status').first()).toContainText('CONECTADO', {
      timeout: 15000,
    });
  });

  test('eco do transcript com client_id não duplica a mensagem', async ({ page }) => {
    const mensagem = 'Teste de deduplicação pelo client_id';

    await page.getByPlaceholder(INPUT).fill(mensagem);
    await page.getByRole('button', { name: 'ENVIAR' }).click();

    // A resposta simulada chega em `caption` pelo WebSocket; no painel de
    // transcrição ela aparece uma vez, como mensagem do JARVIS.
    const transcript = page.locator('aside').last();
    await expect(transcript.getByText('Resposta simulada do Gemini')).toHaveCount(1, {
      timeout: 30000,
    });

    // A mensagem do usuário ficou uma única vez: o eco não a repetiu.
    await expect(transcript.getByText(mensagem)).toHaveCount(1);
  });

  test('histórico persiste e recarrega a conversa pela lista lateral', async ({ page, request }) => {
    const criada = await request.post(`${BASE_URL}/api/sessions`, {
      data: { title: 'Histórico E2E' },
    });
    const { session_id } = await criada.json();
    const enviada = await request.post(`${BASE_URL}/api/chat`, {
      data: { session_id, message: 'Mensagem guardada no histórico' },
      timeout: 30000,
    });
    expect(enviada.status()).toBe(200);

    await page.reload({ waitUntil: 'networkidle' });

    const item = page.getByRole('button', { name: /Histórico E2E/ });
    await expect(item).toBeVisible({ timeout: 15000 });
    await item.click();

    await expect(page.getByText('Mensagem guardada no histórico')).toHaveCount(1, {
      timeout: 20000,
    });
  });

  test('captura de tela existe e cancelar não abre o editor', async ({ page }) => {
    await expect(page.getByRole('button', { name: /CAPTURAR TELA/ })).toBeVisible();

    // Simula o cancelamento no seletor nativo do navegador.
    await page.evaluate(() => {
      Object.defineProperty(navigator, 'mediaDevices', {
        configurable: true,
        value: {
          ...(navigator.mediaDevices ?? {}),
          getDisplayMedia: () => Promise.reject(new DOMException('cancelada', 'AbortError')),
        },
      });
    });
    await page.getByRole('button', { name: /CAPTURAR TELA/ }).click();

    // Cancelamento mostra aviso claro e não abre uma janela vazia.
    await expect(page.getByRole('alert')).toContainText('Captura cancelada');
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.getByPlaceholder(INPUT)).toBeVisible();
  });
});
