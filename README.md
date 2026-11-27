# NutriStock no navegador

Versão de demonstração do **NutriStock** (controle de estoque por lote e validade da NutriDistri) que roda inteira no navegador, sem servidor.

**Acesse:** https://mmagc.github.io/nutristock-site/

O mesmo código Python/FastAPI do sistema roda no navegador com o [Pyodide](https://pyodide.org). Os dados ficam salvos no próprio navegador (IndexedDB). Para voltar aos dados de exemplo, apague os dados do site nas configurações do navegador.

Na primeira visita o carregamento leva cerca de 20 segundos.

## Usuários de teste

| Login | Senha | Perfil |
| --- | --- | --- |
| admin | admin123 | Administrador |
| compras | compras123 | Compras |
| armazem | armazem123 | Armazém |
| vendas | vendas123 | Vendas |
| qualidade | qualidade123 | Qualidade |
| diretoria | diretoria123 | Diretoria |

## Atualizar depois de mudar o sistema

Com as pastas `nutristock` e `nutristock-site` lado a lado:

```bash
powershell -File atualizar.ps1
git add -A
git commit -m "Atualiza o sistema"
git push
```

Trabalho de Laboratório de Engenharia de Software · FATEC São Paulo · 2026
Matheus Gnann Cardoso · Pedro Antonio Motoso · Lucas Manteiga de Castro · Angelo Teixeira de Queiroz
