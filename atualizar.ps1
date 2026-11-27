# Copia o código do sistema (../nutristock/app) para o site e gera o manifest.json.
# Rode de novo sempre que mudar algo no sistema:  powershell -File atualizar.ps1
$ErrorActionPreference = "Stop"
$aqui = $PSScriptRoot
$origem = Join-Path $aqui "..\nutristock\app"
$destino = Join-Path $aqui "app"

if (Test-Path $destino) { Remove-Item -Recurse -Force $destino }
Copy-Item -Recurse $origem $destino
Get-ChildItem $destino -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

$arquivos = Get-ChildItem $destino -Recurse -File |
    ForEach-Object { $_.FullName.Substring($aqui.Length + 1).Replace("\", "/") } |
    Sort-Object
ConvertTo-Json @($arquivos) | Set-Content (Join-Path $aqui "manifest.json") -Encoding utf8
"{0} arquivos copiados" -f $arquivos.Count
