// @ts-check
const { defineConfig } = require('@playwright/test');

// Por defecto corre headless contra SV_BASE_URL (o el 11294 de desarrollo).
// Con SV_HEADED=1 se ve el navegador (con slowMo) para seguir la prueba a ojo.
// Para correr toda la suite sin tocar el sistema real: node tests/run-aislado.cjs
const headed = process.env.SV_HEADED === '1';
const base = (process.env.SV_BASE_URL || 'http://localhost:11294').replace(/\/$/, '');

module.exports = defineConfig({
  testDir: './tests',
  timeout: 60000,
  workers: 1,               // los specs comparten estado (proyecto creado en F1, usado en F2..)
  use: {
    baseURL: base,
    headless: !headed,
    slowMo: headed ? 600 : 0,
    viewport: { width: 1400, height: 900 },
    video: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  reporter: headed ? [['list'], ['html', { open: 'always' }]] : [['list']],
});
