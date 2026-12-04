// Roda o sistema NutriStock (FastAPI) inteiro no navegador, com o Pyodide.
// Cada clique ou envio de formulário vira uma "requisição" entregue ao app Python por ponte.py, sem servidor.
// Usado por sistema.html (carrega e abre na hora) e por index.html, a apresentação, que já carrega o Python
// em segundo plano enquanto o visitante lê, para o sistema abrir rápido no clique.
let py, chamar, atual = "/", ativo = false;
const etapa = t => { const e = document.getElementById("etapa"); if (e) e.textContent = t; };
const salvar = () => new Promise(r => py.FS.syncfs(false, r));
// "no-cache": confere com o site se o arquivo mudou, para nunca rodar telas velhas depois de uma publicação.
const texto = async url => (await fetch(url, { cache: "no-cache" })).text();

async function iniciar() {
  py = await loadPyodide();
  etapa("Preparando o sistema…");
  await py.loadPackage(["micropip", "sqlite3", "sqlalchemy", "jinja2", "pydantic", "bcrypt", "anyio"]);
  await py.pyimport("micropip").install(["fastapi==0.115.12", "python-multipart==0.0.20", "itsdangerous==2.2.0"]);

  etapa("Carregando as telas…");
  const arquivos = await (await fetch("manifest.json", { cache: "no-cache" })).json();
  await Promise.all(arquivos.map(async f => {
    py.FS.mkdirTree("/home/pyodide/" + f.slice(0, f.lastIndexOf("/")));
    py.FS.writeFile("/home/pyodide/" + f, await texto(f));
  }));

  // O banco fica no IndexedDB do navegador: sobrevive a recarregar a página.
  py.FS.mkdirTree("/dados");
  py.FS.mount(py.FS.filesystems.IDBFS, {}, "/dados");
  await new Promise(r => py.FS.syncfs(true, r));

  etapa("Abrindo os dados…");
  await py.runPythonAsync(await texto("ponte.py"));
  await salvar();
  chamar = py.globals.get("chamar");
  // A sessão (login) também sobrevive ao F5, enquanto a aba estiver aberta.
  try {
    py.globals.set("_salvo", sessionStorage.getItem("nutristock-sessao") || "{}");
    py.runPython("import json; cookies.update(json.loads(_salvo))");
  } catch (e) { /* sessionStorage bloqueado: só pede login de novo */ }
}

async function ir(metodo, url, corpo = "", tipo = "", empilhar = true) {
  const u = new URL(url, "http://app" + atual);
  document.body.classList.add("ocupado");
  try {
    const r = await chamar(metodo, u.pathname, u.search.slice(1), corpo, tipo);
    const [status, local, ctype, disp, texto] = r.toJs();
    r.destroy();
    try { sessionStorage.setItem("nutristock-sessao", py.runPython("import json; json.dumps(cookies)")); } catch (e) {}
    if (metodo === "POST") await salvar();
    // Sem login, a raiz manda para a apresentação; aqui o visitante já veio dela, então vai direto ao login.
    if (status >= 300 && status < 400 && local) return ir("GET", local === "/inicio" ? "/login" : local, "", "", empilhar);
    if (ctype.startsWith("text/csv")) return baixar(texto, ctype, disp);
    atual = u.pathname + u.search;
    if (empilhar) history.pushState({ ns: true }, "", "#" + atual);
    mostrar(texto);
  } catch (e) {
    console.error(e);
    alert("Erro ao processar a página: " + e.message);
  } finally {
    document.body.classList.remove("ocupado");
  }
}

function mostrar(html) {
  const doc = new DOMParser().parseFromString(html.replaceAll('"/static/', '"app/static/'), "text/html");
  document.title = doc.title;
  // Usa o mesmo link de estilo (com a versão) que o base.html do app define: a versão fica num lugar só.
  const estilo = doc.querySelector('link[rel="stylesheet"]');
  const atualEstilo = document.querySelector('link[rel="stylesheet"]');
  if (estilo && atualEstilo.getAttribute("href") !== estilo.getAttribute("href")) atualEstilo.href = estilo.getAttribute("href");
  document.body.innerHTML = doc.body.innerHTML;
  // O base.html marca <html class="js"> num script do <head>, que aqui não roda (só o <body> é trocado).
  // Sem essa classe o CSS deixa o menu do celular sempre aberto e o botão ☰ não faz nada.
  document.documentElement.classList.add("js");
  ativo = true;
  // Scripts colocados via innerHTML não rodam: recria cada um.
  document.body.querySelectorAll("script").forEach(s => {
    const novo = document.createElement("script");
    novo.textContent = s.textContent;
    s.replaceWith(novo);
  });
  window.scrollTo(0, 0);
  document.querySelector("[autofocus]")?.focus();
}

function baixar(texto, tipo, disp) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([texto], { type: tipo }));
  a.download = (disp.match(/filename="([^"]+)"/) || [])[1] || "relatorio.csv";
  a.click();
  URL.revokeObjectURL(a.href);
}

const ocupado = () => document.body.classList.contains("ocupado");

document.addEventListener("click", e => {
  const a = e.target.closest("a[href]");
  if (!a || !ativo || a.target || a.hasAttribute("download")) return;
  const href = a.getAttribute("href");
  if (/^(https?:|mailto:|blob:|#)/.test(href)) return;
  e.preventDefault();
  if (!ocupado()) ir("GET", href);
});

document.addEventListener("submit", e => {
  if (e.defaultPrevented || !ativo) return;  // ex.: o usuário respondeu "Cancelar" no confirm()
  e.preventDefault();
  if (ocupado()) return;  // clique duplo: o primeiro envio ainda está sendo processado
  const f = e.target;
  const dados = new URLSearchParams(new FormData(f, e.submitter));
  const acao = f.getAttribute("action") || atual;
  if ((f.getAttribute("method") || "get").toLowerCase() === "get") {
    const u = new URL(acao, "http://app" + atual);
    u.search = dados.toString();
    ir("GET", u.pathname + u.search);
  } else {
    ir("POST", acao, dados.toString(), "application/x-www-form-urlencoded");
  }
});

const naApresentacao = !!document.querySelector(".hero");
let pronto = null;

// Uma carga só, mesmo que o clique chegue antes do fim da carga em segundo plano; se falhar, a próxima tentativa recomeça.
function comecar() {
  if (!pronto) pronto = iniciar().catch(e => { pronto = null; throw e; });
  return pronto;
}

function falhou(e) {
  console.error(e);
  etapa("Não foi possível carregar o sistema: " + e.message + ". Recarregue a página.");
}

function telaCarregando() {
  if (document.querySelector(".carregando")) return;
  document.body.insertAdjacentHTML("beforeend",
    '<div class="carregando sobre" role="status" aria-live="polite">' +
    '<img src="app/static/logo.svg" alt="" width="72" height="72"><h1>Nutri<b>Stock</b></h1>' +
    '<div class="barra-carga"><span></span></div><p id="etapa">Preparando o sistema…</p></div>');
}

async function abrir(rota, empilhar) {
  telaCarregando();
  try {
    await comecar();
    await ir("GET", rota, "", "", empilhar);
  } catch (e) { falhou(e); }
}

window.addEventListener("popstate", () => {
  if (!ativo) return;
  // Voltou da primeira tela do sistema para a apresentação: mostra a apresentação de novo.
  if (naApresentacao && location.hash.length < 2) return location.reload();
  ir("GET", location.hash.slice(1) || "/", "", "", false);
});

if (!naApresentacao) {
  comecar().then(() => ir("GET", location.hash.slice(1) || "/", "", "", false)).catch(falhou);
} else if (location.hash.length > 1) {
  abrir(location.hash.slice(1), false);  // F5 dentro do sistema aberto pela apresentação
} else {
  // Começa a carregar depois que a apresentação terminou de aparecer, para não travar as animações de entrada.
  const fundo = () => comecar().catch(e => console.warn("Carga em segundo plano falhou; tenta de novo no clique.", e));
  const agendar = () => setTimeout(() => (window.requestIdleCallback || setTimeout)(fundo), 1200);
  if (document.readyState === "complete") agendar(); else window.addEventListener("load", agendar);
  document.addEventListener("click", e => {
    const a = e.target.closest('a[href="sistema.html"]');
    if (!a || ativo || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    abrir("/", true);  // já logado: painel; sem login, a raiz leva ao login
  });
}
