# SmartBird — Grafo candidato

Revisão Git `c7a279cb4127d2de8053be1f5902aa7e7ec1ad89`.

| Recorte | Nós | Relações dirigidas | Hiperarestas |
| --- | ---: | ---: | ---: |
| Todo o corpus | 1266 | 3241 | 3 |
| Domínio SmartBird | 712 | 1681 | 3 |
| Infraestrutura e testes | 454 | 1172 | 0 |

Os recortes induzidos omitem relações com endpoints fora do recorte.
O grafo completo tem 108 pares dirigidos com múltiplos tipos de relação.

## Cobertura semântica

| Estado | Registros |
| --- | ---: |
| Confirmados | 290 |
| Novos confirmados | 0 |
| Pendentes de revisão | 48 |
| Invalidados ou substituídos | 12 |

O inventário semântico mantém o histórico e as pendências. O grafo inclui os registros confirmados.

## Hiperarestas históricas

- Diagnóstico no painel: terminal, simulador e envio manual — `reference_updated`.
- Percurso de comando, ACK e resposta — `preserved`.
- Reposição por boia com reserva de origem e relé — `preserved`.

## Formatos

O JSON canônico preserva direção, tipos paralelos, evidências e proveniência.
O HTML é uma projeção Canvas local. Relações paralelas podem se sobrepor visualmente.
O filtro de comunidades usa os escopos do repositório. A validação fica em `validation.json`.
