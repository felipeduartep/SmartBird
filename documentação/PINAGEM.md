# Pinagem do SmartBird

Mapeamento do Arduino Mega 2560 e do ESP8266 NodeMCU conforme o firmware da `main` em 30/11/2026. As tabelas mostram os sinais esperados pelo código. A última seção reúne os detalhes que dependem de conferir o protótipo. 

## Comunicação entre o Mega e o ESP8266

O Mega usa a porta `Serial1` e o ESP8266 usa `SoftwareSerial`. Os dois estão configurados para **9.600 baud, 8N1** (8 bits de dados, sem paridade, 1 bit de parada). A porta USB de diagnóstico usa **115.200 baud**. Na tabela, `TX` transmite e `RX` recebe.

| Componente | Pino do componente | Placa | Pino da placa | Observação |
| --- | --- | --- | --- | --- |
| ESP8266 NodeMCU | D5 / GPIO14 (RX) | Mega 2560 | D18 (TX1) | Mega → ESP. O sinal de 5 V do Mega precisa de adaptação para 3,3 V antes de chegar ao RX do ESP. |
| ESP8266 NodeMCU | D6 / GPIO12 (TX) | Mega 2560 | D19 (RX1) | ESP → Mega. Por este fio chegam os comandos enviados pela ponte. |
| ESP8266 NodeMCU | GND | Mega 2560 | GND | Referência elétrica comum para os dois sinais da UART. |

## LCD e relógio no barramento I²C

O LCD e o relógio de tempo real (RTC) usam **os mesmos dois pinos** do Mega. O firmware escolhe com qual módulo falar pelo endereço I²C.

| Componente | Pino do componente | Placa | Pino da placa | Observação |
| --- | --- | --- | --- | --- |
| LCD 16×2 com adaptador I²C | SDA | Mega 2560 | D20 (SDA) | Linha de dados do visor. Endereço configurado `0x27`. |
| LCD 16×2 com adaptador I²C | SCL | Mega 2560 | D21 (SCL) | Linha de clock compartilhada com o RTC. |
| Relógio de tempo real | SDA | Mega 2560 | D20 (SDA) | Linha de dados do relógio. Endereço configurado `0x68`. |
| Relógio de tempo real | SCL | Mega 2560 | D21 (SCL) | Linha de clock compartilhada com o LCD. |

## Reservatórios de ração e de água

Cada reservatório tem um sensor ultrassônico. O Mega inicia a medição pelo `TRIG` e mede a duração do pulso que retorna pelo `ECHO`.

| Componente | Pino do componente | Placa | Pino da placa | Observação |
| --- | --- | --- | --- | --- |
| Ultrassônico do reservatório de ração | TRIG | Mega 2560 | D22 | Saída do Mega para disparar a medição. |
| Ultrassônico do reservatório de ração | ECHO | Mega 2560 | D23 | Entrada do Mega para ler o eco. |
| Ultrassônico do reservatório de água | TRIG | Mega 2560 | D24 | Saída do Mega para disparar a medição. |
| Ultrassônico do reservatório de água | ECHO | Mega 2560 | D25 | Entrada do Mega para ler o eco. |

## Pote de ração e bebedouro

| Componente | Pino do componente | Placa | Pino da placa | Observação |
| --- | --- | --- | --- | --- |
| HX711 da balança do pote | DT / DOUT | Mega 2560 | D26 | O Mega recebe a leitura da célula de carga pelo HX711. |
| HX711 da balança do pote | SCK / PD_SCK | Mega 2560 | D27 | O Mega envia o clock de leitura ao HX711. |
| Servo da comporta de ração | Sinal | Mega 2560 | D28 | O firmware comanda 45° para fechar e 0° para abrir. |
| Módulo de relé da bomba | IN (controle) | Mega 2560 | D29 | O código envia `HIGH` para ligar a bomba e `LOW` para desligar. A alimentação da bomba passa pelos contatos do relé. |
| Boia do bebedouro | Contato de sinal | Mega 2560 | D30 | Entrada com `INPUT_PULLUP`. O código interpreta `LOW` como nível baixo e `HIGH` como nível adequado. |

## Painel de botões, LEDs e buzzer

Os três botões usam `INPUT_PULLUP`. O resistor interno mantém a entrada em `HIGH` em repouso. Ao pressionar, o botão fecha contato com GND e o Mega lê `LOW`.

| Componente | Pino do componente | Placa | Pino da placa | Observação |
| --- | --- | --- | --- | --- |
| Botão Anterior | Contato de sinal | Mega 2560 | D31 | Volta na navegação. O outro contato vai ao GND. |
| Botão OK | Contato de sinal | Mega 2560 | D32 | Confirma a seleção. O outro contato vai ao GND. |
| Botão Próximo | Contato de sinal | Mega 2560 | D33 | Avança na navegação. O outro contato vai ao GND. |
| LED de sistema | Entrada de acionamento | Mega 2560 | D34 | Acende quando o sistema está operacional. |
| LED de ação | Entrada de acionamento | Mega 2560 | D35 | Acende durante operações de alimentação ou hidratação. |
| LED de aviso | Entrada de acionamento | Mega 2560 | D36 | Pisca quando há aviso, por exemplo, nível baixo em um reservatório. |
| LED crítico | Entrada de acionamento | Mega 2560 | D37 | Pisca quando há falha crítica. |
| Buzzer | Sinal de acionamento | Mega 2560 | D38 | O Mega gera os bipes com `tone()`. |

## Conferência no protótipo

- [ ] **Versão gravada.** Confirmar com quem fez o upload se as duas placas executam o firmware desta revisão.
- [ ] **Relógio.** Ler a identificação do chip. O README principal cita **DS3231** e o documento mestre cita **DS1307**. O código acessa o endereço `0x68` e a ligação do Mega está definida em D20/D21. [README do projeto][readme] · [Documento mestre][mestre]
- [ ] **Alimentação e UART.** Registrar de onde vêm VCC e GND de cada módulo, as fontes do servo e da bomba e qual divisor ou conversor adapta o sinal entre D18 do Mega e D5 do ESP.
- [ ] **Sensores e bomba.** Registrar as ligações da célula de carga ao HX711 e os bornes usados no relé. Conferir se a boia fecha para GND com água baixa e se o relé instalado aciona com `HIGH`, como o código espera.
- [ ] **Painel.** Conferir a ordem dos botões na caixa, as cores e os resistores em série dos LEDs e o circuito de acionamento do buzzer.

## Fontes da pinagem

- Pinos D22 a D38 e uso nos módulos de medição e acionamento. [Hardware_SB.h][hardware] · [Reservatorios.cpp][reservatorios] · [Alimentacao.cpp][alimentacao] · [Hidratacao.cpp][hidratacao]
- LCD, relógio, botões, LEDs e buzzer. [Interface.cpp][interface] · [Tempo.cpp][tempo]
- UART, modo de comunicação selecionado e numeração dos pinos. [Comunicacao.h][modo] · [Comunicacao.cpp][comunicacao] · [Firmware do ESP8266][esp] · [Pinagem oficial do Mega 2560][mega]
- Referência elétrica da comunicação entre placas. [README do firmware do Mega][readme-mega] · [Guia de hardware da Espressif][espressif]

[hardware]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/Sistema_SmartBird_Arduino/Hardware_SB.h
[reservatorios]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/Sistema_SmartBird_Arduino/Reservatorios.cpp
[alimentacao]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/Sistema_SmartBird_Arduino/Alimentacao.cpp
[hidratacao]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/Sistema_SmartBird_Arduino/Hidratacao.cpp
[interface]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/Sistema_SmartBird_Arduino/Interface.cpp
[tempo]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/Sistema_SmartBird_Arduino/Tempo.cpp
[modo]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/Sistema_SmartBird_Arduino/Comunicacao.h
[comunicacao]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/Sistema_SmartBird_Arduino/Comunicacao.cpp
[esp]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/Sistema_SmartBird_ESP8266/Sistema_SmartBird_ESP8266.ino#L701-L715
[readme]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/README.md#L35-L46
[mestre]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/documenta%C3%A7%C3%A3o/Documento_Mestre_SmartBird2.0.md#L333-L337
[readme-mega]: https://github.com/felipeduartep/SmartBird/blob/cfc01b360ad0ec60844b8caf610141140f8e7429/Sistema_SmartBird_Arduino/README.md
[mega]: https://docs.arduino.cc/resources/pinouts/A000067-full-pinout.pdf
[espressif]: https://documentation.espressif.com/esp8266_hardware_design_guidelines_en.html
