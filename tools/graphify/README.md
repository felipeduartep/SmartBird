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
| B. Enriquecimento determinístico | JSON de adições, anotações e supressões justificadas, referenciando IDs de A. Cada operação identifica a regra e a evidência | Recalcular para a mesma revisão de A. Uma regra sem evidência suficiente deixa a relação pendente |
| C. Conhecimento semântico | JSON independente das afirmações, com IDs próprios, endpoints referenciados, grupos de evidência e estado de validação | Usar o último conjunto semântico aprovado. Preservar fatos sustentados, atualizar referências verificáveis e sinalizar alterações de significado |

### Identidade e evidência

- Os IDs de A pertencem à versão fixada do extrator. São estáveis com entradas equivalentes, mas podem mudar com renomeações ou mudanças de qualificação. A reconciliação deve ligar IDs antigos aos novos com base em caminho, símbolo qualificado e evidência única. Ambiguidades exigem revisão.
- IDs introduzidos por B devem usar um namespace de regra e uma chave estável do símbolo, como caminho e nome qualificado. C mantém um ID de afirmação independente da linha atual. Um mesmo símbolo usa referências ao nó existente, sem cópias nas três camadas.
- A identidade lógica de uma relação é `(origem, tipo, destino)`. A orientação é mantida e tipos distintos podem coexistir entre o mesmo par ordenado. Vários locais que sustentam a mesma relação são ocorrências de evidência. Preservar a origem de cada contribuição ao combinar ocorrências.
- Uma evidência aponta para caminho relativo e linha ou intervalo. No intermediário nativo, o blob é obtido no mapa de entradas. Para B e C, vincular também a regra ou afirmação e uma âncora verificável quando a validade depender do trecho. Ausência de declaração local pode ser registrada como referência a entidade externa.
- Uma proveniência inválida, um endpoint removido ou uma âncora que deixou de existir exige revalidação. Uma renomeação comprovada ou uma âncora única pode atualizar a referência. Em C, a edição de texto que pode mudar o significado abre revisão. Remoções e substituições devem deixar a justificativa no relatório.

### Composição e exportação

O compositor recebe A, aplica as operações B com seus IDs e evidências e incorpora apenas `confirmed_ids` de C para a revisão. Cada relação canônica tem identidade `(origem, tipo, destino)`. Provas de várias ocorrências ficam agregadas sem apagar a proveniência. Os três artefatos são exportados a partir do mesmo candidato validado.

Antes de publicar, validar referências e evidências, símbolos dos dois sketches, relações direcionadas, autorrelações, remoções justificadas e estabilidade de duas execuções. A referência de `9c597b4` é **557 nós e 1.140 relações na projeção**, usada para diagnóstico.

## Fase 2

Depois de gerar o intermediário nativo no ambiente fixado, execute o enriquecimento com um novo destino fora da árvore de trabalho. O comando valida a revisão e os IDs dos blobs informados pela camada A e relê apenas as fontes JavaScript e C++ correspondentes, inclusive os sketches. A saída inclui o SHA-256 do `native.json` exato ao qual suas operações se referem.

```text
python -B tools/graphify/enrich_graphify.py --native <diretório-da-fase-1>/native.json --output <novo-json-fora-do-checkout>
python -B -m unittest discover -s tools/graphify -v
```

O intermediário `deterministic_enrichment` contém `operations`, `review` e `metrics`. Cada operação identifica a regra, a identidade lógica, o motivo, as evidências e as referências nativas aplicáveis. A evidência contém caminho, ID do blob, início e fim exclusivo com linhas e colunas de bytes a partir de um, e o SHA-256 do intervalo. IDs `node:<id>` referenciam nós de A. IDs `edge:<índice>` referenciam ocorrências pela posição em `native.json`, protegida pelo hash do arquivo.

- `add_node` cria uma entidade com ID da camada B. Uma entidade externa é definida pelo cabeçalho e pelo nome qualificado quando aplicável. O local de uso fica na evidência.
- `annotate_node` acrescenta atributos verificados, como `qualified_name`, a um ID já existente.
- `add_edge` registra uma ocorrência comprovada de uma relação dirigida. Ocorrências do mesmo par e tipo têm a mesma identidade lógica.
- `suppress_edge` indica qual ocorrência nativa deve ficar fora da vista enriquecida. Quando o destino ou autor da chamada muda, a adição correspondente tem prova e referência à ocorrência original. A saída bruta continua disponível.

### Regras e limites

JavaScript usa Tree-sitter para ligar métodos a objetos literais declarados com `const`, resolver chamadas com receptor identificável e qualificar funções no escopo léxico. Callbacks passados como argumento ou como propriedade de opções recebem nós próprios. Dentro de arrows, `this` segue o escopo léxico; funções comuns têm `this` dinâmico. A regra conserva uma chamada direta e comprovada do método para si mesmo. Receptores com sombreamento, atribuições detectadas à propriedade, seletores computados ou destino incerto entram em revisão quando o trecho identifica um candidato do corpus. A análise não acompanha aliases, protótipos, rebinding, spreads dinâmicos nem a execução dos callbacks. Os IDs novos acompanham caminho e qualificação, e a numeração de callbacks usa a ordem dos registros do mesmo tipo no proprietário. Mover uma fonte ou inserir um registro antes de outro pode mudar IDs. Deslocar linhas sem mudar a árvore mantém os IDs.

C++ usa Tree-sitter e diretivas literais de inclusão. Uma declaração interarquivo precisa coincidir com a definição em nome, assinatura e cabeçalho alcançável. Chamadas usam escopo, aridade e visibilidade; sobrecargas de mesma aridade, resolução por templates e comportamento de macros podem exigir revisão. As provas descrevem o texto disponível, sem simular o pré-processador. Declarações de receptores são resolvidas por escopo e ocorrência anterior à chamada. A identidade de um método externo representa o uso observado, sem afirmar que sua assinatura foi inspecionada na biblioteca. O cabeçalho externo precisa corresponder ao nome do tipo ou à tabela documentada em `EXTERNAL_HEADERS`, que cobre nomes de Arduino, ArduinoJson e RTClib. Ambos os `.ino` são analisados como C++; chamadas livres dentro do mesmo sketch também podem se apoiar na geração de protótipos do Arduino.

As quatro autorrelações conhecidas são tratadas pela evidência de cada chamada. Os callbacks de `review`, `renderHistory` e `render` passam a originar as respectivas chamadas, e `client.loop()` aponta para `PubSubClient.loop()`. A vista diagnóstica de B mantém relações por tripla dirigida, sem montar um grafo oficial. Ligações externas não resolvidas em A e afirmações semânticas serão tratadas separadamente na composição futura.

## Fase 3

Importe a base de `373b85c` uma vez. Nas próximas revisões, forneça o último `semantic.json` aprovado como entrada. Os diretórios de saída precisam ser novos e ficar fora do checkout.

```text
python -B tools/graphify/reconcile_semantics.py bootstrap --official-ref 373b85c --output <diretório-da-base>
python -B tools/graphify/reconcile_semantics.py reconcile --semantic <diretório-da-base>/semantic.json --native <diretório-da-fase-1>/native.json --enrichment <json-da-fase-2> --output <diretório-da-fase-3>
python -B -m unittest discover -s tools/graphify -v
```

O bootstrap determina a camada de cada registro pelo tipo da entidade e pelo significado da relação. Por exemplo, pinos, recursos HTML, links Markdown, declarações, chamadas e despachos extraídos de código pertencem à estrutura. Relações como `evidences` e `documents` com um endpoint conceitual entram no inventário de conhecimento. A trilha de classificação e os casos de taxonomia ambígua ficam em `inventory.json`.

### Dados e critérios

`semantic.json` guarda afirmações em `records`, seletores de endpoints estruturais em `structural_endpoints` e provas reutilizáveis em `evidence`. Uma entidade ou hiperaresta importada conserva seu ID histórico. Uma relação ganha um ID estável da tripla dirigida original. Atualizações de caminho, posição ou ID estrutural alteram os seletores e referências verificadas, mantendo a identidade da afirmação e a evidência original.

Cada prova guarda a revisão, o caminho, o blob e o intervalo de linhas inclusivo da origem e da última verificação, com SHA-256 do texto das linhas normalizado para LF. As âncoras legadas precisam constar no intervalo antes de receber um hash. Os grupos de `support` são cumulativos. Dentro de um grupo, qualquer prova confirmada basta. Evidências explícitas da base são importadas como complementares e ocorrências repetidas da mesma relação, como alternativas. Uma revisão humana pode ajustar os grupos quando tiver prova de equivalência.

| Estado | Critério |
| --- | --- |
| `preserved` | Grupos exigidos sustentados e endpoints resolvidos, sem mudança de posição ou identidade |
| `reference_updated` | Renomeação, deslocamento ou troca de ID estrutural verificados |
| `invalidated` | Remoção comprovada de um endpoint ou de todas as provas de um grupo exigido |
| `review_required` | Conteúdo relevante alterado, evidência ambígua, fragmento encontrado em outro documento ou composição de hiperaresta alterada |
| `unresolved` | Ausência de prova suficiente ou de correspondência estrutural identificável em A+B |

A localização exata tem precedência sobre similaridade. Com blob alterado, a regra exige um intervalo idêntico e único ou um contexto adjacente que desambigue. Renomeações são candidatas quando há blob idêntico ou indicação de `git diff -M`; cada evidência ainda precisa passar pela validação. Um símbolo renomeado exige declaração compatível após trocar o identificador, testemunho inalterado do corpo e um único candidato. O Git confirma a identidade do arquivo. A existência de um arquivo por si só não prova o conteúdo de uma afirmação.

Uma revisão que confirma o mesmo fato mantém seu ID e registra em `supersedes` as provas substituídas, preservando seus identificadores e conteúdos originais. Para invalidar ou substituir um fato de forma explícita, use `records[ID].retirement` com `revision` ancestral, `reason` justificado e `evidence` com os IDs de provas originadas nessa revisão. `successor`, quando informado, aponta para um registro do mesmo tipo e a cadeia precisa ser acíclica. A aposentadoria preserva o último estado confirmado e continua válida mesmo que o trecho antigo reapareça. O reconciliador valida provas atuais e históricas e relata inconsistências em `integrity_errors`.

`review.json` registra estados, motivos, antes/depois de evidências e endpoints, mudanças nas fontes, possíveis lacunas e `confirmed_ids` para a composição futura. Estados pendentes não integram essa lista. O significado e o status histórico de uma afirmação, como `pendente_físico`, continuam registrados. A confirmação automatizada verifica a continuidade da evidência, sem revalidar o comportamento físico ou gerar novas afirmações.

### Auditoria da estrutura

Das 213 lacunas históricas da Fase 2, 152 pedem trabalho estrutural adicional, 32 têm uma representação alternativa no mesmo ponto de chamada e 29 correspondem a diferenças de identidade em dependências Python. Das 343 ocorrências em revisão, 147 têm um candidato estrutural para investigação e 196 foram classificadas como limites aceitáveis das regras atuais. A categoria de limite indica retenção da dúvida. Ela não autoriza confirmar um destino por nome.

Em `35c79b2`, com a política normal, a saída bruta incluiu 568 nós e 1.274 relações. Em uma cópia descartável da mesma revisão, retirar somente os cinco arquivos acrescentados pela Fase 1 reduziu a saída a 528 nós e 1.164 relações. A projeção caiu de 601/1.249 para 557/1.140. Essa diferença mede o código e a documentação rastreados da automação, sem contar a Fase 2 que no checkout da investigação ainda estava na árvore de trabalho. Recomenda-se manter o corpus atual para diagnóstico e oferecer uma projeção de domínio separada, com inventário de cobertura próprio, antes de decidir sobre exclusões para publicação.

## Fase 4

O inventário permanente fica em `tools/graphify/data/semantic.json`. Ele conserva as afirmações e evidências originadas da base oficial `373b85c` e os estados verificados nas reconciliações. O diretório `tools/graphify/data/` fica fora do corpus estrutural pela seleção de blobs e pela regra de `.graphifyignore` usada pelo CLI do Graphify. Os relatórios e a versão reconciliada de cada execução ficam no diretório de saída, fora do checkout. A promoção exige um candidato aprovado pelas barreiras de publicação.

Execute com o ambiente fixado nas fases anteriores. O argumento `--revision` deve nomear a revisão das fontes no Git. O valor abaixo reproduz a validação desta fase; o motor e o inventário são lidos do checkout que executa o comando.

```powershell
$dest = Join-Path $env:TEMP ('smartbird-candidate-' + [guid]::NewGuid().ToString('N'))
python -B tools/graphify/candidate_graphify.py --revision 215cb4b --output $dest
python -B -m unittest discover -s tools/graphify -v
```

No Linux, use um caminho novo, como `$(mktemp -d)/candidate`, como argumento de `--output`. A opção `--semantic` seleciona outro inventário aprovado. O código `0` indica candidato aprovado pelas barreiras locais, o código `1` registra falha de execução ou validação, e o código `2` indica erro na chamada.

### Escopo e regras adicionais

Nós de arquivos representam recursos rastreados, com prova do blob inteiro quando apropriado. A análise literal verifica caminhos de Markdown e atributos HTML `href` e `src`. Links para código com fragmento de linha exigem intervalo válido. A análise de HTML trata recursos locais e a de Markdown ignora blocos de código cercados. Fragmentos arbitrários, referências dinâmicas e resolução de recursos na Web ficam fora desta regra.

As regras de hardware identificam declarações Tree-sitter de constantes inteiras `constexpr`, em cabeçalhos dedicados ao hardware ou usadas como primeiro argumento de uma API reconhecida de pinos. A classificação como pino exige declaração única alcançável pelo grafo de includes locais e evidência no ponto de uso. As outras declarações dos cabeçalhos dedicados ficam como constantes. Essa prova descreve o código, sem inferir montagem física.

O JSON inclui `scope` em cada nó, com firmware, Web, documentação, infraestrutura, testes, dependências externas e conhecimento conceitual. A função `projection()` calcula recortes induzidos para diagnóstico. A interface HTML filtra pelos mesmos escopos por meio do seletor de comunidades. Há um só grafo canônico.

### Barreiras e arquivos gerados

O motor valida o vínculo entre as três camadas, fontes e intervalos pelo blob do Git, identidades, direção, referências, membros de hiperarestas e pontos de entrada dos sketches. Supressões exigem evidência no mesmo local e uma substituição rastreável à ocorrência nativa. Autorrelações exigem prova de recursão. Erros de integridade e perdas injustificadas de registros históricos bloqueiam a execução. Dúvidas semânticas justificadas ficam no inventário para revisão. Ambiguidades estruturais ficam em `structural-review.json`. O relatório verifica caminhos absolutos e padrões reconhecíveis de credenciais.

Uma execução local faz duas extrações completas independentes e compara os três artefatos, a reconciliação e a comparação histórica antes de disponibilizar o candidato. Tempos e logs de processo ficam fora desse conteúdo determinístico. A verificação confere o SHA-256 dos artefatos oficiais antes e depois e compara seu conteúdo com os blobs aprovados usando normalização de LF/CRLF.

- `graph.json` é o multigrafo dirigido canônico, com chave de aresta igual ao tipo da relação. Consolida ocorrências e conserva a camada e o identificador de origem de cada contribuição. O comando executa `graphify query` e `graphify path` contra esse arquivo.
- `graph.html` usa o exportador Canvas autônomo do Graphify. O validador decodifica o payload e compara direção, tipos, paralelismo e membros das hiperarestas com o JSON. Linhas paralelas podem se sobrepor no desenho. O detalhamento de evidências fica no arquivo canônico.
- `GRAPH_REPORT.md` apresenta os recortes e o estado das hiperarestas. `validation.json`, `historical-comparison.json`, `semantic-review.json` e `structural-review.json` registram as decisões e as lacunas individualmente. `semantic-reconciled.json` é a proposta de inventário seguinte.

## Fase 5 — validação integrada

A referência do ensaio local é `c8e7ec0`. O cenário A executa duas extrações completas dessa revisão e compara os hashes de A, B, do inventário e da revisão semântica de C, além dos três artefatos. Use um Python com as dependências do lock e um diretório novo fora do checkout.

```powershell
$dest = Join-Path $env:TEMP ('smartbird-evolution-' + [guid]::NewGuid().ToString('N'))
python -B -m unittest discover -s tools/graphify -v
python -B tools/graphify/validate_evolution.py --revision c8e7ec0 --output $dest
```

O ensaio usa clones Git locais descartáveis e commits destacados para os cenários B–Q. A consulta histórica continua disponível nesses clones. `evolution.json` agrega expectativas e observações. Cada cenário salva seu diagnóstico, código de saída, tempo, métricas da etapa alcançada e comparação com o candidato de referência. O delta de identidades é registrado quando há dois candidatos aprovados. Em falhas anteriores à composição, métricas e deltas ficam indisponíveis.

Um link Markdown quebrado ainda falha na barreira de endpoints. Os IDs de arquivo ausente produzidos pelo Graphify têm o prefixo do snapshot temporário removido para tornar o diagnóstico portátil. A renomeação validada corrige os links no próprio commit descartável.

### Continuidade do inventário

O inventário reconciliado preserva o estado pendente, a prova original, a última prova verificada e a última revisão confirmada. Uma dúvida de significado ou de correspondência em A+B exclui a afirmação e seus registros dependentes da camada confirmada. O candidato pode ser aprovado e publicado com essas pendências em `semantic-reconciled.json` se passar as barreiras de integridade. Uma execução bloqueada após a reconciliação exporta `semantic-pending.json` para revisão. Quando a prova retorna, a mesma identidade pode voltar ao conjunto confirmado. Remoções comprovadas e decisões explícitas do inventário registram a justificativa para invalidar ou substituir uma afirmação. Provas corrompidas, referências inexistentes, endpoints ausentes em relações canônicas e perdas indevidas do histórico bloqueiam a publicação.

A publicação grava o inventário reconciliado e os três artefatos em um único commit. O campo `publication` liga os hashes dos artefatos à revisão de fontes validada, enquanto `baseline` continua apontando para a referência histórica. A próxima validação verifica os blobs da publicação e usa o inventário permanente para reconciliar as provas.

### Workflow e comparação estrutural

`graphify-test.yml` continua manual e somente leitura. A matriz Windows/Linux instala o lock em Python 3.14.7, roda a suíte e os ensaios A–Q e compara os hashes dos candidatos e dos intermediários da mesma revisão. O job Linux executa a validação em namespace sem rede depois da instalação. Os relatórios e os três artefatos de A são anexados à execução. Os clones de teste ficam no runner.

A revisão semântica do workflow em `8fb5309` preserva a identidade da afirmação histórica e delimita o isolamento de rede à validação no Linux. O inventário exige provas separadas da instalação pelo lock, da versão fixada e da execução no namespace. As seis referências substituídas permanecem no campo `supersedes` das provas revisadas.

A auditoria das pendências históricas pode ser repetida com `python -B tools/graphify/audit_phase5.py --prior <candidato-fase4> --current <candidato-HEAD> --output <auditoria.json>`. A comparação resolve diferenças de identidade por arquivo rastreado ou por ocorrência e endpoints, e registra representações alternativas separadamente. Destinos inferidos somente do nome continuam pendentes.

### Atualização automática na main

| Evento | Comportamento |
| --- | --- |
| PR para `main` ou grupo para merge queue | Executa **Validar candidato Graphify** sobre a revisão combinada, inclusive sem mudanças relevantes no corpus. Mudanças de `graphify-out/` são recusadas nesse fluxo de desenvolvimento. |
| Push na `main` | Compara corpus, inventário e hashes publicados da revisão integrada. Um pacote já atual encerra a execução. Qualquer revisão que ainda precise de atualização, incluindo mudanças apenas no inventário, passa pela geração. |
| Disparo manual | Com `publish: false`, gera somente candidato e relatórios. Com `publish: true`, o job de escrita exige a `main` e o modo autorizado. |

O job de leitura executa duas gerações isoladas e envia o candidato e os diagnósticos ao Actions. O resumo mostra a revisão, as métricas disponíveis, os erros bloqueantes, as pendências e o estado da publicação. Use `validation.json` para localizar falhas de integridade, `semantic-review.json` para consultar provas e dependências e `historical-comparison.json` para comparar gerações. O workflow experimental continua disponível para a comparação Windows/Linux.

Os pushes da `main` usam grupos de concorrência por revisão, por isso uma execução antiga agendada fora de ordem não cancela a validação da ponta mais recente. O publicador exige que a revisão validada ainda coincida com a ponta remota e usa um push fast-forward com guard. Um avanço mesmo fora do corpus dispara nova avaliação. Se a execução mais recente falhar por um problema externo, repita `workflow_dispatch` na ponta atual depois de corrigir a causa.

#### Ativação no GitHub

1. Confira a proteção atual em **Settings → Rules → Rulesets** ou **Settings → Branches**. Quando a política permite ao publicador escrever por fast-forward, defina `GRAPHIFY_PUBLISH_MODE` como `direct` em **Settings → Secrets and variables → Actions → Variables**, após validar o código.
2. Em **Settings → Actions → General → Workflow permissions**, confira se o Actions pode honrar `contents: write` no job de publicação. Os jobs de validação usam `contents: read`. O job de escrita publica apenas o `graph.json`, `graph.html`, `GRAPH_REPORT.md` e `semantic.json` aprovados.
3. Depois de uma execução de PR bem-sucedida, selecione o nome efetivo de **Validar candidato Graphify** em **Require status checks to pass before merging**, se a política adotada exigir o check. Preserve as exigências de revisão e as restrições contra force push e exclusão. Confirme que as regras ainda permitem o modo escolhido antes de ativá-lo.
4. Após o merge, acompanhe a execução da `main` e confira o SHA registrado em `built_at_commit`, os hashes e o resultado do publicador no Actions. `built_at_commit` identifica a revisão de fontes e pode anteceder o commit que publica o pacote.

Se as regras passarem a exigir PR para todos os publicadores, mantenha `direct` desabilitado. A variável `GRAPHIFY_PUBLISH_MODE=pr` ainda não habilita publicação. Para adotar esse modo, implemente e autorize um PR dedicado, com verificação obrigatória do pacote aprovado e da mesma base da `main`, regeneração em caso de avanço e revisão conforme a política da branch. [Checks obrigatórios no GitHub](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks) · [Gatilhos do `GITHUB_TOKEN`](https://docs.github.com/en/actions/concepts/security/github_token)
