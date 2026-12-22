# Protocolo de comunicação do SmartBird

Especificação do contrato **`v: "1.0"`** implementado entre painel, ponte e Mega. A numeração histórica do documento (por exemplo, v0.2.3), a identificação do sketch da ponte e o campo `firmware_version` do Mega têm ciclos independentes.

[Transporte](#transporte) · [Transações](#transações) · [Catálogo](#catálogo-de-comandos) · [Leituras](#leituras-e-mensagens-espontâneas) · [Erros](#erros-e-diagnóstico)

## Transporte

| Percurso | Transporte | Conteúdo |
| --- | --- | --- |
| Painel → broker → ESP8266 | Navegador via MQTT sobre WSS, porta padrão do painel 8084 e caminho `/mqtt`. ESP via MQTT/TLS em 8883. Publicação e assinatura de comandos com QoS 1 | `smartbird/gaiola01/comandos`. Um objeto JSON compacto, sem CR/LF internos, sem retenção. |
| ESP8266 → Mega e Mega → ESP8266 | SoftwareSerial ↔ Serial1, 9600 baud, 8N1, uma linha por mensagem | O emissor termina cada objeto com LF. Limite de 1024 bytes de JSON, além do terminador. |
| ESP8266 → broker → painel | Publicação e assinatura de estado com QoS 0, sem retenção | `smartbird/gaiola01/status` recebe ACK, resposta, erro e telemetria. |

O painel compõe os tópicos com o identificador escolhido. A ponte está configurada para `gaiola01`. A entrega MQTT de um comando e sua aceitação pelo Mega são etapas distintas. QoS 1 permite reentrega. O despachante no Mega não mantém histórico de IDs executados.

## Transações

O painel escolhe um `id` textual de três dígitos entre os livres na sessão. O Mega exige texto não vazio. O cliente envia `v`, `type: "command"`, `source: "web"`, `action` e `data` (sempre objeto, inclusive `{}`). O Mega identifica sua origem como `arduino`. O ACK contém `id` e `status`. Com `accepted`, aguarde `response` com o mesmo `id`, `status: "success"` e `data`. Com `rejected`, a transação se encerra no ACK. Um `error` pode encerrar uma solicitação sem ACK. Nos acionamentos manuais o Mega retorna `started`, enquanto o painel espera `completed` e pode exibir confirmação incompleta mesmo após o acionamento. Use o `id` para associar os pacotes, inclusive quando o tópico também recebe telemetria.

```mermaid
sequenceDiagram
    participant W as Painel
    participant B as Broker
    participant E as ESP8266
    participant M as Mega
    W->>B: get_system_info com ID
    B->>E: comando
    E->>M: JSON e LF
    M-->>E: ACK accepted
    M-->>E: response com versões
    E-->>B: duas publicações em status
    B-->>W: ACK e resposta com o mesmo ID
```

Consulta completa, com ID ilustrativo. Cada bloco corresponde a uma publicação ou linha UART.

```json
{"v":"1.0","type":"command","id":"001","source":"web","action":"get_system_info","data":{}}
```

```json
{"v":"1.0","type":"ack","id":"001","source":"arduino","status":"accepted"}
```

```json
{"v":"1.0","type":"response","id":"001","source":"arduino","status":"success","data":{"device":"smartbird","controller":"arduino_mega_2560","firmware_version":"0.1.0","protocol_version":"1.0"}}
```

O painel serializa os comandos. Painel e ponte aguardam até **5 s** pelo ACK e **15 s** pela resposta após a aceitação. A ponte tem um buffer de comando pendente e uma fila de três mensagens no retorno. A ponte só envia um novo comando com essa fila vazia e descarta o comando que esperou 3,5 s ou mais. Se a fila encher, descarta a mensagem nova. A ponte libera sua transação ao expirar o prazo. O painel pode perder a confirmação de uma ação já iniciada. Consulte o estado antes de decidir sobre nova tentativa.

## Catálogo de comandos

| `action` | Entrada em `data` | Resultado de sucesso ou condição principal |
| --- | --- | --- |
| `get_status` | `{}` | Estado geral, alimentação, hidratação, RTC, manutenção, reservas e potes. |
| `get_telemetry` | `{}` | Resposta identificada com o conjunto de medições descrito abaixo. |
| `get_schedule` | `{}` | `feeding` e `watering`, cada qual com `enabled` e lista `times`. |
| `get_system_info` | `{}` | Identidade e versões, conforme exemplo. |
| `feed_manual` | `{}` | `module: "feeding"` e `result: "started"`. Depende de peso-alvo válido e balança disponível. |
| `water_manual` | `{}` | `module: "watering"` e `result: "started"`. Requer pote baixo e origem disponível. Um ciclo em curso pode causar recusa. |
| `ack_cleaning` | `{}` | `cleaning_due: false` e `maintenance_timer_reset: true` após registrar a limpeza. |
| `set_schedule` | Objetos `feeding` **e** `watering` | Substitui as duas agendas após validação e persistência. Retorna `schedule_updated: true`. |
| `remove_schedule` | `module` (`feeding` ou `watering`), `time` em `HH:MM` | Remove horário ativo correspondente. Retorna `module`, `time` e `removed: true`. |
| `set_feeding_config` | `target_weight_g` numérico de 1 a 500 e `max_duration_ms` inteiro de 1000 a 120000 | Fora de um ciclo ativo, grava e devolve os dois valores e `configuration_updated: true`. Os dois campos são obrigatórios. |
| `set_watering_config` | Ação reconhecida | Retorna `CONFIG_NOT_SUPPORTED` para esta configuração do hardware. |
| `sync_time` | `datetime` no formato `YYYY-MM-DDTHH:MM:SS±HH:MM` | Grava a hora local no RTC e devolve `rtc_updated: true` e `datetime`. Verifica data, ano de 2020 a 2099 e deslocamento até 14:00. |

Em `set_schedule` cada módulo recebe até quatro horários distintos em `HH:MM`, de 00:00 a 23:59. A interface física edita em intervalos de meia hora. Para desabilitar, envie `enabled: false` e `times: []`. Uma agenda desabilitada com horários é recusada. O interpretador também assume falso para `enabled` ausente e aceita ausência de `times` numa agenda desabilitada. A leitura de volta deriva `enabled` da existência de horários ativos. Se falhar a gravação, o Mega restaura as agendas anteriores em RAM.

```json
{"v":"1.0","type":"command","id":"002","source":"web","action":"set_schedule","data":{"feeding":{"enabled":true,"times":["08:00","17:30"]},"watering":{"enabled":false,"times":[]}}}
```

Exemplo técnico de configuração aceita pelo validador de campos do Mega. Valores ilustrativos, sujeitos aos testes e à calibração do equipamento.

```json
{"v":"1.0","type":"command","id":"003","source":"web","action":"set_feeding_config","data":{"target_weight_g":25,"max_duration_ms":15000}}
```

## Leituras e mensagens espontâneas

| Campo dentro de `data` | Significado |
| --- | --- |
| `reservoirs.food`, `reservoirs.water` | Cada origem contém `level_percent`, `distance_cm`, `valid` e `low`. Interpretar os números junto com a validade. |
| `containers.food_bowl` | `weight_g` e `valid` para a balança do pote. |
| `containers.water_bowl` | `level_state` (`ok`, `low` ou `unknown`), `low` e `valid`. A boia informa estado binário. |
| `get_status` | `system` pode ser `initializing`, `operational`, `alert` ou `error`. `feeding` e `watering` são textos (`idle`, `checking`, `running`, `completed` ou `error`). `maintenance` é `alert` ou `normal` e `rtc` é `available` ou `failure`. Inclui reservas e potes. |
| Telemetria | Inclui reservas e potes. `feeding` agrupa `state`, `bowl_weight_g`, `weight_valid` e `gate_open`. `watering` agrupa `state`, `pump_on` e `bowl_level`. `maintenance` agrupa `cleaning_due` e `alert_active`. |

A ponte solicita uma amostra periódica em janela disponível, com intervalo nominal de 60 s. Envia pela UART `{"v":"1.0","type":"telemetry_request","source":"esp8266"}`. O Mega responde com `type: "telemetry"`, `source: "arduino"` e `data`, sem `id` ou `status`. A transmissão dessa amostra avança por partes. O painel também pode solicitar `get_telemetry`, que percorre o fluxo normal de ACK e resposta identificada.

A mensagem interna `{"v":"1.0","type":"connectivity","wifi":true,"mqtt":true}` informa os dois booleanos ao Mega, sem resposta. A ponte a envia sempre que o Wi-Fi ou o MQTT conecta ou cai. O Mega só indica MQTT conectado quando Wi-Fi também está conectado. O painel possui tratamento de `event` e o simulador pode gerar eventos. O painel reconhece `data.name` com `feeding_completed`, `watering_completed`, `reservoir_low`, `container_level_low`, `cleaning_due` e `scheduled_execution_missed`. O firmware atual do Mega não emite esses eventos. Para confirmar o fim de um ciclo, examine leituras e estado posteriores.

## Erros e diagnóstico

| `error.code` | `error.message` emitida pelo Mega |
| --- | --- |
| `INVALID_JSON` | `JSON could not be parsed` |
| `INVALID_MESSAGE` | `Empty message` ou `Required command fields are missing or invalid` |
| `UNSUPPORTED_VERSION` | `Protocol version is not supported` |
| `UNKNOWN_COMMAND` | `Command is not recognized by this firmware` |
| `CONFIG_NOT_SUPPORTED` | `Watering configuration is not supported by the current hardware configuration` |
| `INTERNAL_ERROR` | `Could not send status response` |

O envelope de erro usa `v`, `type: "error"`, `source` e o objeto `error`. Inclui `id` quando o Mega consegue recuperá-lo. Um pedido válido recusado por condições físicas ou configuração pode gerar apenas `ack/rejected`, sem mensagem detalhada. Uma linha grande demais pode ser descartada no transporte antes da avaliação do protocolo. A reconexão reabre a inscrição nos tópicos. Não há garantia de recuperar amostras ou respostas perdidas.

As implementações de referência são o [despachante do Mega](../firmware/arduino-mega/Protocolo.cpp), o [transporte serial](../firmware/arduino-mega/Comunicacao.cpp), a [ponte](../firmware/esp8266/esp8266.ino) e o [cliente web](../apps/web/app.js). Para investigar intervalos e reconexão, consulte [ESP8266](esp8266.md) e [sistema web](sistema-web.md).

## Histórico da especificação

A edição 0.1.0 definiu o envelope inicial. A 0.2.0 introduziu a ponte, os tópicos e a sequência pedido/ACK/resposta. A 0.2.1 documentou o NodeMCU, dois tópicos, UART a 9600 baud e limite de 1024 bytes. A 0.2.2 separou as reservas dos potes. A 0.2.3 propôs `adequate` para a boia. O valor enviado pelo Mega e reconhecido pelo painel para nível adequado é `ok`. Para avaliar mudanças de contrato, confronte os três participantes e conserve essa distinção entre proposta e implementação.
