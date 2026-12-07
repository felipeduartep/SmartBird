# Automação do Graphify no SmartBird

## Fase 1

O comando `update_graphify.py` resolve a revisão Git uma vez, copia os blobs selecionados para um snapshot descartável e executa a API estrutural `graphify.extract.extract` em um processo novo. A versão do Graphify e as dependências instaladas são verificadas contra `requirements.lock`. A extração usa cache inicialmente vazio, segue `.graphifyrc` e opera com entradas versionadas e sem credenciais de API.

O corpus abrange as fontes rastreadas em `apps/`, `docs/`, `firmware/`, `.github/workflows/` e `tools/graphify/`, mais os READMEs, instruções e configurações da raiz listados no motor. A detecção do Graphify aplica as regras de exclusão e seleciona código e documentos com suporte estrutural. A cópia parte de blobs Git para evitar diferenças de checkout como LF/CRLF. A árvore de trabalho pode conter mudanças locais, mas o resultado sempre descreve a revisão solicitada. Use um diretório de saída novo, fora do checkout.

### Execução local

Use Python 3.14 e um ambiente virtual dedicado. Os comandos a seguir assumem execução na raiz do repositório e um ambiente recém-criado.

**Windows PowerShell**

```powershell
$venv = Join-Path $env:TEMP 'smartbird-graphify-venv'
$result = Join-Path $env:TEMP ('smartbird-native-' + [guid]::NewGuid().ToString('N'))
py -3.14 -m venv $venv
$python = Join-Path $venv 'Scripts/python.exe'
& $python -m pip install -r tools/graphify/requirements.lock
& $python -B tools/graphify/update_graphify.py --revision HEAD --output $result
& $python -B -m unittest discover -s tools/graphify -v
```

**Linux**

```sh
work=$(mktemp -d)
python3.14 -m venv "$work/venv"
"$work/venv/bin/python" -m pip install -r tools/graphify/requirements.lock
"$work/venv/bin/python" -B tools/graphify/update_graphify.py --revision HEAD --output "$work/result"
"$work/venv/bin/python" -B -m unittest discover -s tools/graphify -v
```

A opção `--repo` permite indicar a raiz ou um subdiretório de outro checkout. Os testes de integração usam a revisão `9c597b4` e os blobs de `373b85c`, que precisam estar disponíveis localmente.

- `native.json` contém a revisão, a versão do esquema, o gerador, o mapa de caminhos para IDs de blobs Git, os alvos de extração e as listas `nodes`, `edges` e `hyperedges`. Os caminhos de origem são relativos à raiz, com barras `/`. A camada é `native` e cada registro mantém campos de origem, localização e confiança do extrator. As relações preservam a orientação emitida.
- `unresolved_endpoints` lista os IDs que a saída bruta referencia sem nó correspondente, incluindo os stubs que o montador do Graphify normalmente cria. A montagem em memória serve apenas para medir a projeção comparável à investigação.
- `run.json` guarda status, tempos, métricas, inventário dos sketches, autorrelações, fontes ignoradas pelo extrator e os avisos e erros capturados. O tempo e os logs ficam fora do intermediário para permitir comparação byte a byte.
- O código `0` indica intermediário válido para revisão. O código `1` indica falha de extração ou gravação. O código `2` indica erro nos argumentos, na resolução da revisão ou no diretório de destino. Em falhas da extração, consulte `run.json`. Uma saída com código `0` ainda pode conter avisos de análise parcial e autorrelações.

## Contrato entre as três camadas

| Camada | Armazenamento e proveniência | Regra de atualização |
| --- | --- | --- |
| A. Estrutura nativa | `native.json` versionado por esquema, com IDs emitidos pelo Graphify, relações brutas e revisão dos blobs | Reextrair toda a estrutura da revisão. Declarar limitações no relatório da execução |
| B. Enriquecimento determinístico | Futuro JSON de adições, correções e supressões justificadas, referenciando IDs de A. Cada operação identifica a regra, sua versão e a evidência | Recalcular a cada execução. Uma regra sem evidência suficiente deixa a relação pendente |
| C. Conhecimento semântico | Futuro JSON dos fatos já aprovados, com IDs próprios, endpoints referenciados e evidências. Reaproveitar o último conjunto publicado | Preservar fatos sustentados, atualizar referências verificáveis e sinalizar alterações de significado |

### Identidade e evidência

- Os IDs de A pertencem à versão fixada do extrator. São estáveis com entradas equivalentes, mas podem mudar com renomeações ou mudanças de qualificação. A reconciliação deve ligar IDs antigos aos novos com base em caminho, símbolo qualificado e evidência única. Ambiguidades exigem revisão.
- IDs introduzidos por B devem usar um namespace de regra e uma chave estável do símbolo, como caminho e nome qualificado. C mantém um ID de afirmação independente da linha atual. Um mesmo símbolo usa referências ao nó existente, sem cópias nas três camadas.
- A identidade lógica de uma relação é `(origem, tipo, destino)`. A orientação é mantida e tipos distintos podem coexistir entre o mesmo par ordenado. Vários locais que sustentam a mesma relação são ocorrências de evidência. Preservar a origem de cada contribuição ao combinar ocorrências.
- Uma evidência aponta para caminho relativo e linha ou intervalo. No intermediário nativo, o blob é obtido no mapa de entradas. Para B e C, vincular também a regra ou afirmação e uma âncora verificável quando a validade depender do trecho. Ausência de declaração local pode ser registrada como referência a entidade externa.
- Uma proveniência inválida, um endpoint removido ou uma âncora que deixou de existir exige revalidação. Uma renomeação comprovada ou uma âncora única pode atualizar a referência. Em C, a edição de texto que pode mudar o significado abre revisão. Remoções e substituições devem deixar a justificativa no relatório.

### Composição e exportação futuras

O compositor receberá o intermediário A, aplicará as operações B com seus IDs e evidências e incorporará as afirmações C reconciliadas para a revisão. A saída canônica precisa conservar múltiplos tipos por par dirigido. Se uma visualização usar um grafo simples, a projeção deve preservar papéis e ocorrências como metadados e ser verificada contra a saída canônica. A etapa de exportação produzirá os três artefatos a partir do mesmo candidato validado.

Antes de publicar, validar referências e evidências, símbolos dos dois sketches, relações direcionadas, autorrelações, remoções justificadas e estabilidade de duas execuções. A referência de `9c597b4` é **557 nós e 1.140 relações na projeção**, usada para diagnóstico. A saída bruta mantém quatro autorrelações espúrias conhecidas, três em callbacks de `apps/web/app.js` e uma em `client.loop()` no ESP8266. A próxima fase deve corrigir a atribuição dessas chamadas com evidência do receptor e do callback.
