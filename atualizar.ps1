# Copia o código do sistema (../nutristock/app) para o site, gera o manifest.json e a página de apresentação (index.html).
# Rode de novo sempre que mudar algo no sistema:  powershell -File atualizar.ps1
$ErrorActionPreference = "Stop"
$aqui = $PSScriptRoot
$origem = Join-Path $aqui "..\nutristock\app"
$destino = Join-Path $aqui "app"

if (Test-Path $destino) { Remove-Item -Recurse -Force $destino }
Copy-Item -Recurse $origem $destino
Get-ChildItem $destino -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

# O Python só precisa dos arquivos de texto; imagens e fontes o navegador busca direto do site.
$arquivos = Get-ChildItem $destino -Recurse -File |
    Where-Object { $_.Extension -notin ".jpg", ".png", ".woff2" } |
    ForEach-Object { $_.FullName.Substring($aqui.Length + 1).Replace("\", "/") } |
    Sort-Object
ConvertTo-Json @($arquivos) | Set-Content (Join-Path $aqui "manifest.json") -Encoding utf8

# A apresentação é o mesmo landing.html do servidor, com os caminhos do site.
$landing = Get-Content (Join-Path $destino "templates\landing.html") -Raw -Encoding utf8
$landing = $landing.Replace('"/static/', '"app/static/').Replace('href="/login"', 'href="sistema.html"')
# ...e já carrega o Python em segundo plano (carregador.js), para o sistema abrir rápido no clique.
$landing = $landing.Replace('</head>', "  <link rel=`"stylesheet`" href=`"carregador.css`">`n</head>")
$landing = $landing.Replace('</body>', "<script src=`"https://cdn.jsdelivr.net/pyodide/v0.27.7/full/pyodide.js`" defer></script>`n<script src=`"carregador.js`" defer></script>`n</body>")
[IO.File]::WriteAllText((Join-Path $aqui "index.html"), $landing, (New-Object Text.UTF8Encoding $false))
"{0} arquivos copiados; index.html gerado" -f $arquivos.Count
