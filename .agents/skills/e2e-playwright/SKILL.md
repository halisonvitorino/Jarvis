---
name: e2e-playwright
description: Executar testes E2E com Playwright para a aplicação web Jarvis. Usar quando o usuário solicitar "executar testes E2E", "testar funcionalidade Jarvis" ou "validar fluxo de páginas".
---

# Testes E2E da aplicação Jarvis

## Premissas

- A aplicação Jarvis está em execução local
- Os arquivos de teste estão em `tests/e2e/`, nomenclatura `*.spec.ts`

## Procedimento

1. Executar `npx playwright test --headed`
2. Se houver falhas, executar `npx playwright show-report` para visualizar o relatório
3. Para depuração de teste único, executar `npx playwright test <arquivo> --debug`

## Restrições

- Não modificar o código-fonte da aplicação
- Se a aplicação não estiver iniciada, primeiro informar ao usuário para iniciar o Jarvis
