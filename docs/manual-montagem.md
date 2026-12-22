# Manual de montagem e validação em bancada

Este roteiro reúne o material previsto pelo firmware e a sequência de verificação do protótipo acadêmico. O repositório permite reproduzir a parte lógica da montagem. Para fechar o esquema elétrico da unidade física, o montador precisa identificar os módulos, fontes, chicotes e proteções instalados. Registre essas informações ao lado do [mapa de pinos](pinagem.md).

[Material](#material-e-ferramentas) · [Ligações](#preparação-elétrica) · [Gravação](#preparação-e-gravação-das-placas) · [Ensaios](#calibração-e-testes-individuais) · [Integração](#teste-integrado-e-aceite)

## Material e ferramentas

| Conjunto previsto nas fontes | Material para separar | Identificação a conferir na peça |
| --- | --- | --- |
| Controle e rede | Arduino Mega 2560, ESP8266 NodeMCU, cabos USB de dados e conexão UART adaptada | Revisão da placa, serigrafia, circuito de adaptação 5 V → 3,3 V. |
| Origem de água e ração | Dois reservatórios e dois sensores ultrassônicos TRIG/ECHO | Modelo, tensão lógica, altura útil e afastamento da superfície. |
| Pote de ração | Célula de carga, HX711, servo e mecanismo de comporta | Capacidade da célula, terminais, tensão e corrente do servo, limites mecânicos. |
| Bebedouro | Boia de contato, módulo de relé, bomba e tubulação | Orientação da boia, polaridade do módulo, carga dos contatos e tensão da bomba. |
| Tempo e interface | RTC I²C, LCD 16×2 I²C, três botões, quatro LEDs e buzzer | Modelo do RTC, bateria, endereços, resistores dos LEDs e circuito do buzzer. |
| Bancada e estrutura | Fontes adequadas aos módulos, cabos, conectores, fixações e separação física entre eletrônica e água | Capacidade das fontes sob carga e percurso dos retornos. O histórico mecânico está no [Documento Mestre](documento-mestre.md#memória-do-projeto). |

Use multímetro para continuidade e tensão, balança ou massa de referência para o HX711, régua para os reservatórios e computador com Arduino IDE ou CLI e monitor serial. Um analisador lógico compatível com os níveis pode ajudar a distinguir transmissão e recepção na UART.

## Preparação elétrica

1. Trabalhe com o conjunto desligado e sem ave. Separe a alimentação dos atuadores para que a bomba e a comporta possam ficar desenergizadas durante os testes iniciais. A bomba pode receber comando automaticamente já na partida se a boia indicar nível baixo.
2. Identifique no Mega as linhas D22–D30 de sensores e acionamentos. Ligue os sinais conforme a [tabela consolidada](pinagem.md#mapa-consolidado-de-sinais). Confirme o pinout e a alimentação de cada periférico pelo modelo físico. Não aplique tensão de carga a uma entrada lógica.
3. Ligue RTC e LCD **em paralelo** a SDA/D20 e SCL/D21. Confira pull-ups e referência comum. Ligue a boia e os botões de forma a fecharem para GND. Use resistores em série nos LEDs e estágio de acionamento compatível com o buzzer.
4. Interligue Mega TX1/D18 → adaptador 5 V para 3,3 V → ESP RX/GPIO14. Faça ESP TX/GPIO12 → Mega RX1/D19 com compatibilidade conferida. Una os GND de referência da UART. Meça a tensão no lado ESP antes de conectar sua entrada.
5. Identifique alimentação, retorno e circuito de comando do servo e da bomba pelo modelo instalado. Verifique se o relé desenergizado mantém a bomba desligada. Confirme capacidade da fonte e dos contatos para a carga. Faça o primeiro ensaio do relé com a bomba desconectada.
6. Separe tubulações e recipientes da eletrônica. Confira fixação, curso da comporta, drenagem, continuidade e ausência de curto antes de alimentar. Registre conexões ainda desconhecidas para revisão de bancada.

## Preparação e gravação das placas

Abra o sketch dentro da pasta correspondente para incluir os módulos adjacentes. No Mega, prepare core AVR, ArduinoJson 7, Servo, HX711, RTClib com dependências, LiquidCrystal_I2C compatível, Wire e EEPROM. No ESP, prepare core ESP8266, ESP8266WiFi, WiFiClientSecure, SoftwareSerial, PubSubClient e ArduinoJson. Os registros de versões e alvos ficam nos [READMEs do Mega](../firmware/arduino-mega/README.md) e [do ESP](../firmware/esp8266/README.md).

Na raiz do repositório, com as dependências já instaladas:

```sh
arduino-cli compile --fqbn arduino:avr:mega firmware/arduino-mega
arduino-cli compile --fqbn esp8266:esp8266:nodemcuv2 firmware/esp8266
arduino-cli board list
```

Configure Wi-Fi e MQTT somente na cópia local do sketch destinada à gravação. Obtenha os dados de acesso com o responsável. Confira se o broker e o dispositivo correspondem ao painel. Selecione a placa e a porta identificadas e use **Carregar** no Arduino IDE, uma placa por vez. Para usar o CLI, substitua os parâmetros entre aspas pela porta local de cada placa:

```sh
arduino-cli upload -p "PORTA_DO_MEGA" --fqbn arduino:avr:mega firmware/arduino-mega
arduino-cli upload -p "PORTA_DO_ESP" --fqbn esp8266:esp8266:nodemcuv2 firmware/esp8266
```

Mantenha o Mega em modo Serial1 para a integração com a ponte. Abra o monitor USB a 115200 baud para diagnóstico. O enlace entre as placas opera a 9600. Compare os registros da inicialização com o estado no LCD.

## Calibração e testes individuais

| Ensaio | Procedimento | Evidência para continuar |
| --- | --- | --- |
| Hora e painel | Teste anterior, OK e próximo. Confira as seis telas. Sincronize com uma hora conhecida e observe após reiniciar. | Horário coerente, LCD legível e navegação sem acionamento indevido. |
| Ultrassônicos | Meça distâncias em vazio e cheio com a régua. Observe distância, validade e percentual em estados intermediários. | Menor distância corresponde a maior nível. Com eco inválido, a leitura é sinalizada. Documente os valores usados. |
| Balança | Deixe o pote vazio na posição definitiva antes do boot (tara). Adicione e retire massa conhecida e compare as leituras. | Leitura estável e próxima à referência dentro da tolerância definida pela equipe. `zerarBalanca` e `calibrarBalanca` existem no firmware, sem comando remoto nem menu exposto. Encaminhe desvios ao responsável antes de dosar. |
| Comporta | Em bancada supervisionada, verifique a posição fechada e o curso previsto. Teste um alvo válido com massa conhecida, sem ave. | Ao atingir o alvo o firmware fecha a comporta. Confirmar fechamento mecânico sem forçar o servo. |
| Boia e relé | Com potência da bomba desligada, varie a boia e verifique a leitura. Teste com a reserva de origem válida e depois indisponível. | Nível baixo e origem disponível permitem acionamento. Nível adequado desliga. Registre a polaridade real dos contatos. |
| Hidráulica | Só depois dos testes elétricos conecte a bomba conforme suas especificações e acompanhe um ciclo com água. | Verifique vazão, parada na boia, ausência de transbordamento/vazamento e comportamento no limite de tempo. |
| Manutenção e memória | Registre uma limpeza real, configure um horário, releia e reinicie com saídas em condição segura. | Hora, horário e marco de limpeza coerentes. A bomba e a comporta começam pelas rotinas normais de boot. |

## Teste integrado e aceite

- [ ] Confira no monitor da ponte conexão Wi-Fi, sessão MQTT e assinatura de comandos. Derrube a rede e confira se o LCD passa a indicar a desconexão.
- [ ] No painel conectado ao equipamento correto, desative o simulador e consulte `get_system_info`. Guarde hora, ID, ACK e resposta, sem incluir dados de acesso.
- [ ] Atualize o dashboard. Compare as duas reservas, o peso e a boia com observações físicas. Aguarde também uma telemetria periódica em condições de rede livre.
- [ ] Teste um horário supervisionado de cada módulo. Observe início, término, limites e estado posterior. Registre as diferenças entre o texto do painel e o estado real descritas no [guia web](sistema-web.md).
- [ ] Interrompa a conectividade em condição de bancada segura. Confira funcionamento local e retorno das consultas após reconectar. Evite repetir acionamentos cujo resultado ainda seja desconhecido.
- [ ] Registre modelo das placas e módulos, revisão gravada, medições, resultado de cada ensaio e pendências. Entregue o [manual do usuário](manual-usuario.md) somente após validar a unidade física.
