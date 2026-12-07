# Pinagem do SmartBird

Mapa lógico para montar e desenhar o protótipo Mega 2560 + ESP8266 NodeMCU. Cada linha identifica as duas pontas de uma conexão ou um grupo de alimentação ainda a medir. As direções são relativas à placa da primeira coluna. O domínio de E/S indica o lado do controlador. A tensão de alimentação de um módulo ou carga deve ser obtida da peça instalada.

Abra a vista superior da placa desejada: [pinagem do Arduino Mega 2560](assets/pinagem-arduino-mega.svg) ou [pinagem do ESP8266 NodeMCU](assets/pinagem-esp8266.svg). Os números dos pinos correspondem aos da tabela abaixo.

## Mapa consolidado de sinais

| Placa e pino | Categoria | Sinal no código | Outra ponta | Tipo, direção e domínio | Função e observação |
| --- | --- | --- | --- | --- | --- |
| Mega D18/TX1 | UART | `Serial1` TX | ESP D5/GPIO14 RX | Serial, saída 5 V → entrada 3,3 V | Dados do Mega. Adaptar o nível antes do ESP. |
| ESP D6/GPIO12 | UART | `portaMega` TX | Mega D19/RX1 | Serial, saída 3,3 V → entrada do Mega | Comandos, pedido de telemetria e conectividade. Conferir níveis no receptor. |
| Mega D20/SDA | I²C | `Wire` SDA | LCD SDA e RTC SDA | Dados, bidirecional, dreno aberto | Mesma rede para os dois módulos. Medir a tensão de pull-up e conferir compatibilidade. |
| Mega D21/SCL | I²C | `Wire` SCL | LCD SCL e RTC SCL | Clock do mestre, dreno aberto | LCD em `0x27`, RTC em `0x68`. |
| Mega D22 | Sensor de ração | `TRIG_ALIMENTO` | Ultrassônico da origem, TRIG | Pulso, saída Mega 5 V | Dispara medição da reserva de ração. |
| Mega D23 | Sensor de ração | `ECHO_ALIMENTO` | Mesmo sensor, ECHO | Pulso, entrada Mega | Duração do eco. Conferir nível do módulo. |
| Mega D24 | Sensor de água | `TRIG_AGUA` | Ultrassônico da origem, TRIG | Pulso, saída Mega 5 V | Dispara medição da reserva de água. |
| Mega D25 | Sensor de água | `ECHO_AGUA` | Mesmo sensor, ECHO | Pulso, entrada Mega | Duração do eco. Conferir nível do módulo. |
| Mega D26 | Balança | `HX711_DT_ALIMENTO` | HX711 DOUT/DT | Digital, entrada Mega | Amostras do conversor da célula de carga. |
| Mega D27 | Balança | `HX711_SCK_ALIMENTO` | HX711 PD_SCK/SCK | Clock, saída Mega 5 V | Conferir tensão lógica do módulo HX711. |
| Mega D28 | Atuador | `SERVO_COMPORTA` | Sinal do servo | Pulsos de controle, saída Mega | Comandos de 45° fechado e 0° aberto. Conferir curso e batentes com a mecânica livre. |
| Mega D29 | Atuador | `RELE_BOMBA_AGUA` | Entrada de controle do relé | Digital, saída Mega | HIGH solicita bomba ligada. Conferir polaridade do módulo e os contatos usados. |
| Mega D30 | Sensor de pote | `SENSOR_BOIA_AGUA` | Boia de dois fios para GND | Entrada digital com pull-up do Mega | Fechado/LOW = baixo. Aberto/HIGH = adequado. Cabo aberto pode simular pote adequado. |
| Mega D31 | Interface | `BOTAO_ANTERIOR` | Botão anterior para GND | Entrada digital com pull-up | Ativo em LOW. |
| Mega D32 | Interface | `BOTAO_OK` | Botão OK para GND | Entrada digital com pull-up | Confirma seleção em LOW. |
| Mega D33 | Interface | `BOTAO_PROXIMO` | Botão próximo para GND | Entrada digital com pull-up | Ativo em LOW. |
| Mega D34 | Indicador | `LED_SISTEMA` | LED de sistema | Digital, saída Mega | Aceso em estado operacional. Resistor em série. |
| Mega D35 | Indicador | `LED_ACAO` | LED de ação | Digital, saída Mega | Aceso durante verificação ou operação ativa. Resistor em série. |
| Mega D36 | Indicador | `LED_AVISO` | LED de aviso | Digital, saída Mega | Pisca em aviso. Resistor em série. |
| Mega D37 | Indicador | `LED_CRITICO` | LED crítico | Digital, saída Mega | Pisca em falha crítica. Resistor em série. |
| Mega D38 | Indicador | `BUZZER_INTERFACE` | Entrada do circuito do buzzer | Tom, saída Mega | `tone()` gera bipes. Verificar tipo, corrente e necessidade de estágio de acionamento. |
| Mega GND ↔ ESP GND | Referência | Terra da UART | Retorno comum das placas | Referência de sinal, 0 V | Identificar o retorno no desenho e na montagem. |
| Fontes e módulos | Alimentação | Sem definição no firmware | Alimentação lógica, servo, circuito da bomba | Potência, tensões e correntes a confirmar | Documentar cada origem, polaridade e retorno. Manter corrente de carga fora dos GPIOs. |
| Célula de carga | Medição | Entrada analógica do HX711 | Terminais de excitação e sinal do módulo | Analógico diferencial | Identificar terminais pela peça. Cor de fio e ordem do conector exigem conferência física. |

A UART das placas usa **9600 baud, 8N1**. O diagnóstico USB usa **115200 baud**. Os nomes D5/D6 pertencem à serigrafia NodeMCU. Para outra revisão, identificar GPIO14/GPIO12 antes de ligar. O código do Mega especifica D22–D38 no [Hardware_SB.h](../firmware/arduino-mega/Hardware_SB.h). D18–D21 decorrem dos periféricos Serial1 e Wire e da [pinagem oficial do Mega 2560](https://docs.arduino.cc/resources/pinouts/A000067-full-pinout.pdf). O domínio elétrico do ESP é descrito no [datasheet do ESP8266EX](https://documentation.espressif.com/0a-esp8266ex_datasheet_en.pdf).

## Como conferir a tabela nas fontes

| Linhas | Implementação que consome ou produz o sinal |
| --- | --- |
| UART | [Seleção de porta](../firmware/arduino-mega/Comunicacao.h), [transporte do Mega](../firmware/arduino-mega/Comunicacao.cpp) e [SoftwareSerial da ponte](../firmware/esp8266/esp8266.ino). |
| I²C e interface | [LCD, botões, LEDs e buzzer](../firmware/arduino-mega/Interface.cpp) e [registradores do RTC](../firmware/arduino-mega/Tempo.cpp). |
| Sensores e atuadores | [Reservatórios](../firmware/arduino-mega/Reservatorios.cpp), [HX711 e servo](../firmware/arduino-mega/Alimentacao.cpp), [boia e relé](../firmware/arduino-mega/Hidratacao.cpp). |

## Conferência física e preparação dos SVGs

- [ ] Fotografar as duas placas na orientação de leitura, identificar revisão e conferir a posição de cada conector.
- [ ] Ler a marcação do RTC. DS1307 e DS3231 aparecem em documentos históricos. Endereço I²C, sozinho, não resolve o modelo.
- [ ] Medir alimentações, nível da UART no RX do ESP e pull-ups I²C. Registrar o adaptador de nível, fontes e pontos de GND.
- [ ] Identificar modelo dos ultrassônicos, bornes do relé, potência da bomba, chicote da célula de carga, orientação da boia e curso seguro do servo.
- [ ] Registrar cores físicas, resistores, acionamento do buzzer e ordem dos botões. Validar cada ligação por continuidade com o equipamento desligado.
- [ ] Conferir os dois SVGs acima na bancada, especialmente a adaptação de nível Mega → ESP, o barramento I²C compartilhado e as ligações de potência. Para acompanhar o fluxo de controle, consultar a [arquitetura do Documento Mestre](documento-mestre.md#arquitetura).
