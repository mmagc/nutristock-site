// Ajudante do agente "tester": abre o NutriStock num navegador de verdade (Playwright) e faz login.
// Uso num script do agente:
//   const { abrir, ir, preencher, enviar, mensagens, foto, fechar } = require("/caminho/tests/tester/sessao.js");
//   const s = await abrir({ usuario: "vendas", senha: "vendas123" });
//   await ir(s, "Clientes"); ...
// Cada execução começa num navegador limpo: o site guarda os dados no IndexedDB do próprio navegador,
// então o teste parte dos dados de exemplo e não mexe nos dados de mais ninguém.
const path = require("path");
const { chromium } = require("playwright");

const URL_PADRAO = process.env.NUTRISTOCK_URL || "https://mmagc.github.io/nutristock-site/sistema.html";
const PASTA_FOTOS = process.env.TESTER_FOTOS || path.join(process.cwd(), "tester-fotos");

// Espera o carregador.js terminar uma requisição (ele marca <body class="ocupado"> enquanto processa).
async function esperar(page) {
  await page.waitForFunction(() => !document.body.classList.contains("ocupado") && !document.querySelector(".carregando"),
    null, { timeout: 120000 });
}

async function abrir({ usuario, senha, url = URL_PADRAO, celular = false } = {}) {
  const browser = await chromium.launch();
  const context = await browser.newContext(celular ? { viewport: { width: 390, height: 844 }, isMobile: true } : {});
  const page = await context.newPage();
  const erros = [];
  page.on("pageerror", e => erros.push(String(e)));
  page.on("console", m => { if (m.type() === "error") erros.push(m.text()); });
  page.on("dialog", d => d.accept());  // confirm() do sistema: aceita, como um usuário que clica OK
  await page.goto(url);
  // Primeira carga do Pyodide: ~20 s, às vezes mais.
  await page.waitForSelector('input[name="login"], nav.menu', { timeout: 180000 });
  await esperar(page);
  const s = { browser, context, page, erros, usuario };
  if (usuario) await entrar(s, usuario, senha);
  return s;
}

async function entrar(s, usuario, senha) {
  const { page } = s;
  if (!(await page.$('input[name="login"]'))) await ir(s, "/logout");
  await page.fill('input[name="login"]', usuario);
  await page.fill('input[name="senha"]', senha);
  await page.click('form button, form [type="submit"]');
  await esperar(page);
  if (await page.$('input[name="login"]')) {
    throw new Error(`Login de "${usuario}" falhou: ${(await mensagens(s)).join(" | ") || "tela de login continua aberta"}`);
  }
  s.usuario = usuario;
}

// Vai a uma tela pelo texto do link no menu ("Clientes") ou pela rota ("/clientes").
async function ir(s, destino) {
  const { page } = s;
  if (destino.startsWith("/")) {
    await page.evaluate(r => { const a = document.createElement("a"); a.href = r; document.body.appendChild(a); a.click(); a.remove(); }, destino);
  } else {
    const link = page.locator("nav.menu a", { hasText: destino }).first();
    if (!(await link.isVisible())) await page.click(".menu-botao").catch(() => {});  // menu do celular fechado
    await link.click();
  }
  await esperar(page);
}

// Preenche campos pelo atributo name: { documento: "...", nome: "...", tipo: "restaurante" }.
async function preencher(s, campos, formulario = "form[method=post]") {
  const form = s.page.locator(formulario).first();
  for (const [nome, valor] of Object.entries(campos)) {
    const campo = form.locator(`[name="${nome}"]`).first();
    const tag = await campo.evaluate(e => e.tagName.toLowerCase());
    if (tag === "select") await campo.selectOption(String(valor));
    else await campo.fill(String(valor));
  }
}

// Clica num botão (pelo texto) ou envia o primeiro formulário POST.
async function enviar(s, textoBotao) {
  const { page } = s;
  if (textoBotao) await page.getByRole("button", { name: textoBotao }).first().click();
  else await page.locator("form[method=post] button").first().click();
  await esperar(page);
}

// Avisos e erros mostrados na tela (.msg-ok, .msg-erro…).
async function mensagens(s) {
  return s.page.$$eval(".msg", ms => ms.map(m => `${m.className.replace("msg ", "")}: ${m.textContent.trim()}`));
}

// Linhas da primeira tabela da tela, como listas de textos.
async function tabela(s, seletor = "table") {
  return s.page.$$eval(`${seletor} tbody tr`, trs => trs.map(tr => [...tr.cells].map(td => td.textContent.trim())));
}

async function foto(s, nome) {
  require("fs").mkdirSync(PASTA_FOTOS, { recursive: true });
  const arq = path.join(PASTA_FOTOS, `${nome}.png`);
  await s.page.screenshot({ path: arq, fullPage: true });
  return arq;
}

async function fechar(s) { await s.browser.close(); }

module.exports = { abrir, entrar, ir, preencher, enviar, mensagens, tabela, foto, fechar, esperar, URL_PADRAO };
