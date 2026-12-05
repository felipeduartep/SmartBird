# SmartBird — Documento Mestre do Projeto

O SmartBird é um protótipo acadêmico para cuidar da oferta de ração e água e acompanhar uma instalação para aves domésticas. O problema tem duas partes distintas. É preciso saber quanto resta **na origem** e verificar o que chegou **ao recipiente acessível à ave**. Um reservatório cheio pode coexistir com um pote vazio. Por isso o projeto combina sensores nos dois locais e mantém as decisões de acionamento junto ao equipamento.

[Arquitetura](#arquitetura) · [Ciclos de operação](#ciclos-de-operação) · [Falhas](#falhas-e-recuperação) · [Histórico](#memória-do-projeto) · [Glossário](#glossário) · [Documentos](#onde-continuar)

## Arquitetura

```mermaid
flowchart LR
    L[Landing page] -->|Link| W[Painel web]
    W <-->|MQTT sobre WSS| B[Broker EMQX]
    B <-->|MQTT sobre TLS| E[ESP8266]
    E <-->|UART com JSON por linha| M[Arduino Mega 2560]
    S[Sensores dos reservatórios e potes] --> M
    M --> A[Servo e relé da bomba]
    M <-->|I2C| R[RTC]
    M <-->|Configurações e agendas| P[EEPROM interna]
    I[Botões] --> M
    M --> V[LCD, LEDs e buzzer]
```

| Subsistema | Responsabilidade | Fronteira que importa para o desenvolvimento |
| --- | --- | --- |
| Mega 2560 | Lê sensores, aplica horários e limites, comanda saídas e mantém a interface física | A mesma lógica atende pedidos do painel e do agendador. Uma resposta de início precede a conclusão física. |
| ESP8266 NodeMCU | Faz a ponte Wi-Fi/MQTT com a serial do Mega, solicita amostras e informa a conectividade | Gerencia o tempo e a ordem das transações. Uma conexão MQTT bem-sucedida só confirma a conexão com o broker. |
| Broker | Encaminha comandos e publicações de estado entre clientes inscritos | Os tópicos separam o equipamento e o sentido da comunicação. A indisponibilidade afeta a operação remota. |
| Painel web | Conecta o navegador diretamente ao broker, correlaciona respostas, apresenta amostras e permite editar agendas | Os dados exibidos dependem da última mensagem recebida. O simulador mantém um equipamento separado em memória. |
| Landing page | Apresenta o projeto e dá acesso ao painel | É uma aplicação estática independente, sem responsabilidade pelo controle. |

No [diagrama vetorial da arquitetura](assets/arquitetura-sistema.svg), acompanhe os comandos do painel até o Mega e as leituras no sentido inverso. A UART transporta ambos no mesmo par TX/RX. Os potes e os reservatórios possuem sensores distintos. A potência da bomba percorre o circuito comandado pelo relé. A linha entre Mega e relé representa apenas o comando lógico.

## Ciclos de operação

**Ração.** O sensor ultrassônico mede a distância até a superfície do reservatório. A balança do pote mede o peso com o HX711. Ao chegar um horário ou pedido manual, o módulo de alimentação verifica a disponibilidade da balança e o alvo configurado. Compara o peso atual com o alvo e abre a comporta somente enquanto precisa completar o pote. Perda de leitura ou tempo esgotado encerra o ciclo em erro. O alvo é o peso a atingir no pote, e o software faz a tara durante a inicialização.

**Água.** O segundo ultrassônico mede a reserva de origem. A boia no bebedouro fornece dois estados. Com nível baixo e reserva válida acima do limite, o módulo pode ligar a bomba por iniciativa local, independentemente da agenda. Ao atingir nível adequado, desliga o relé. Um horário com o pote já abastecido pode ser atendido sem acionamento. O sistema observa o comando elétrico da bomba e a mudança da boia, sem medição direta de vazão.

**Tempo e limpeza.** O relógio local dá referência às duas agendas e ao intervalo de limpeza. O operador pode ajustar a hora pelo painel conectado. A EEPROM recupera os horários e o marco da última limpeza após um reinício. A pessoa realiza a limpeza e confirma na interface. O registro da confirmação também depende de hora válida e de gravação bem-sucedida.

**Comando remoto.** O navegador publica uma mensagem identificada. A ponte aguarda uma janela livre na UART. O Mega valida a ação, emite o ACK e, quando aceito, responde com dados. Para acompanhar a evolução física, o painel recebe uma consulta ou amostra posterior. O histórico no navegador e a confirmação no LCD ajudam a localizar em qual etapa uma operação parou.

## Decisões de projeto

| Decisão | Consequência prática |
| --- | --- |
| Separar conectividade e automação em duas placas | Uma queda de Wi-Fi não interrompe a leitura da boia, o painel físico ou horários com RTC válido. |
| Manter estado compartilhado em `DadosSistema` e concentrar a coordenação no Mega | Protocolo e LCD consultam a mesma representação de sensores, configuração e operação. |
| Usar JSON delimitado por fim de linha e um identificador por comando | Uma transação pode ser acompanhada do navegador até a serial. Buffers pequenos exigem limite de tamanho e coordenação dos envios. |
| Alternar dois registros de EEPROM | Na inicialização, o Mega pode recuperar o registro íntegro mais recente se a última escrita ficou incompleta. Leituras e operações em curso começam de novo. |
| Usar hora local no RTC | A agenda continua sem rede. A data e o fuso do dispositivo usado para sincronizar precisam estar corretos. |
| Separar apresentação pública e painel operacional | Cada aplicação pode ser servida por HTTP estático ou publicada com sua própria raiz na Vercel. |

## Falhas e recuperação

| Observação | Primeira verificação | Efeito esperado |
| --- | --- | --- |
| Reserva sem leitura válida | Eco, distância e referências de cheio/vazio | O percentual perde utilidade. A hidratação depende de leitura de origem válida. |
| Balança inválida ou alvo zero | Tara, HX711, configuração persistida | O início da alimentação pode ser recusado. Uma leitura que falha durante a operação leva ao fechamento. |
| Água baixa depois do limite de bombeamento | Origem, boia, circuito de potência e passagem de água | A bomba desliga. O bloqueio por tempo persiste enquanto a boia indicar nível baixo. |
| Perda de hora | RTC, alimentação do relógio e sincronização | Horários e limpeza ficam comprometidos. Funções locais que independem da hora ainda têm seus próprios intertravamentos. |
| Painel sem retorno | Identificador do equipamento, assinatura, ponte, UART e último ACK | O resultado pode ser desconhecido. Conferir o estado antes de repetir um acionamento. |
| Reinício durante uma operação | Posição real da comporta, pote, hora e último registro íntegro | O boot inicializa as saídas e carrega configurações. Pendências em RAM se perdem. |

## Memória do projeto

O Documento Mestre acompanha o projeto desde a definição dos subsistemas e da demonstração acadêmica. A revisão **2.2** ainda previa ESP32. A **2.3** consolidou Mega + ESP8266, painel HTML/CSS/JavaScript, ponte MQTT/UART, potes distintos dos reservatórios e boia binária. Há menções históricas ao HiveMQ e a diferentes modelos de RTC. A implementação examinada integra EMQX e acessa o RTC pelo endereço `0x68`. A marcação do chip precisa ser conferida na placa.

A proposta mecânica da 2.3 combinava MDF e peças opacas impressas em 3D. As referências discutidas eram reservatórios de aproximadamente **60 × 80 × 150 mm**, duas furações de **16 mm** nas tampas, margem de **2,5 mm** na saída de ração e calha de **280 mm** com curva de **90°**. São medidas de projeto. A reprodução requer medição das peças, folgas, fixação e proteção contra água na montagem real.

A antiga sequência de trabalho continua útil para demonstrações: validar cada sensor, ensaiar as saídas sem carga, testar a malha local e só então adicionar a ponte e o painel. Uma demonstração reproduzível acompanha um comando de consulta, uma operação supervisionada e a continuidade local após perda de rede. A edição integral anterior está no histórico Git em `b124c24:docs/arquitetura.md`.

### Da proposta à bancada

| Proposta registrada nas revisões anteriores | Situação atual e evidência que falta |
| --- | --- |
| Módulos ultrassônicos como o HC-SR04 e geometria prismática dos reservatórios | A interface TRIG/ECHO e a conversão por distância estão implementadas. Identificar os sensores instalados e medir zona cega, dispersão da ração e altura útil no reservatório real. |
| Minisservos como SG90/MG90S para a saída de grãos | O firmware comanda dois ângulos. Torque disponível, folga, vedação e risco de travamento com a ração usada requerem ensaio mecânico. |
| Minibomba submersível e circuito de chaveamento | O controle por relé está implementado. Identificar tensão nominal, corrente na partida, tubulação e vazão antes de dimensionar fonte e tempo de abastecimento. |
| Proteção do animal durante a fabricação e a demonstração | Conferir pontos de aprisionamento, estabilidade dos potes e acesso a peças móveis. O roteiro histórico prevê testes de desenvolvimento e apresentações preliminares sem animais vivos. |
| Trabalho em equipe por subsistema | Uma mudança no JSON exige conferir produtor, ponte e consumidor. Uma mudança de sinal físico exige conferir o cabeçalho, o módulo, a tabela de pinos e o ensaio correspondente. |

## Limitações e evolução

A boia de dois fios não diferencia nível adequado de cabo aberto. A telemetria de bomba e comporta reflete saídas lógicas. A ponte tem fila finita e sua configuração TLS atual dispensa a verificação do certificado do servidor. O atalho de peso-alvo do painel omite a duração exigida pelo Mega. Nos acionamentos manuais, o Mega confirma o início e o painel espera uma confirmação de término. Essas limitações afetam a interpretação de testes mesmo quando a comunicação funciona.

A equipe informou compilação dos dois firmwares, testes locais das aplicações e aprovação da validação estrutural experimental do Graphify. A confirmação elétrica da montagem, a calibração dos sensores e os ensaios de falha e recuperação exigem bancada. Como evolução do protótipo, fazem sentido alinhar o formulário ao contrato, validar a identidade do broker e estudar sensores de fluxo ou supervisão de cabo. A versão 2.3 também discutiu, como possibilidades, um aplicativo móvel, séries históricas de consumo, monitoramento de temperatura/umidade e câmera. Esses itens permanecem propostas históricas. Uma versão comercial constitui outro projeto.

## Glossário

| Termo | Significado no SmartBird |
| --- | --- |
| Reservatório / pote | Origem do insumo / recipiente de consumo. Percentual de reserva, gramas de ração e estado da boia têm significados diferentes. |
| RTC / EEPROM | Relógio de tempo real / memória que mantém configurações quando o Mega é desligado. |
| UART / I²C | Enlace serial entre placas / barramento de dois sinais usado pelo LCD e pelo relógio. |
| MQTT / broker | Protocolo de publicação e assinatura / servidor que encaminha mensagens por tópico. |
| ACK / telemetria | Confirmação de aceitação ou recusa / amostra do estado e das medições. |
| WSS / TLS | WebSocket seguro usado pelo navegador / camada criptográfica usada pelos clientes de rede. |

## Onde continuar

- Para seguir uma decisão do controlador até o hardware, leia [Arduino Mega](arduino-mega.md) e [pinagem](pinagem.md).
- Para rastrear uma mensagem entre placas, consulte o [protocolo oficial](protocolo-comunicacao.md) e a [ponte ESP8266](esp8266.md).
- Para trabalhar no navegador, consulte o [sistema web](sistema-web.md).
- Para preparar a bancada ou operar o equipamento, use o [manual de montagem](manual-montagem.md) e o [manual do usuário](manual-usuario.md).
