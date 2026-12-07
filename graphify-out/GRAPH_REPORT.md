# Graph Report - SmartBird  (2026-12-06)

## Corpus Check
- Corpus is ~49,360 words - fits in a single context window. You may not need a graph.

## Summary
- 623 nodes · 1501 edges · 23 communities (22 shown, 1 thin omitted)
- Extraction: 96% EXTRACTED · 4% INFERRED · 0% AMBIGUOUS · INFERRED: 56 edges (avg confidence: 0.85)
- Extração semântica local pelo agente. Contagem de tokens não disponibilizada.

## Graph Freshness
- Built from commit: `ab1da263`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Painel web · 0
- Estado_SB / arduino-mega · 1
- documento-mestre / Landing page · 2
- Protocolo / protocolo-comunicacao · 3
- Ponte ESP8266 / esp8266 · 4
- Persistencia / arduino-mega · 5
- Estado_SB / Tempo · 6
- Validador Graphify · 7
- Workflow experimental / README · 8
- Estado_SB / Interface · 9
- Interface / Hardware_SB · 10
- Estado_SB · 11
- Alimentacao / Hardware_SB · 12
- Estado_SB · 13
- Estado_SB · 14
- Interface · 15
- Interface · 16
- Interface · 17
- Interface · 18
- Interface · 19
- Estado_SB · 20
- Interface · 21

## God Nodes (most connected - your core abstractions)
1. `DadosSistema` - 65 edges
2. `processarMensagem()` - 32 edges
3. `render()` - 23 edges
4. `ConfiguracoesPersistidas` - 21 edges
5. `render()` - 19 edges
6. `send()` - 18 edges
7. `AgendaDiaria` - 18 edges
8. `inicializarControle()` - 17 edges
9. `mount()` - 17 edges
10. `validate()` - 16 edges

## Surprising Connections (you probably didn't know these)
- `processarMensagem()` --dispatches--> `ack_cleaning`  [EXTRACTED]
  firmware/arduino-mega/Protocolo.cpp → docs/protocolo-comunicacao.md
- `processarMensagem()` --dispatches--> `feed_manual`  [EXTRACTED]
  firmware/arduino-mega/Protocolo.cpp → docs/protocolo-comunicacao.md
- `processarMensagem()` --dispatches--> `get_schedule`  [EXTRACTED]
  firmware/arduino-mega/Protocolo.cpp → docs/protocolo-comunicacao.md
- `processarMensagem()` --dispatches--> `get_status`  [EXTRACTED]
  firmware/arduino-mega/Protocolo.cpp → docs/protocolo-comunicacao.md
- `processarMensagem()` --dispatches--> `get_system_info`  [EXTRACTED]
  firmware/arduino-mega/Protocolo.cpp → docs/protocolo-comunicacao.md

## Import Cycles
- 1-file cycle: `tools/graphify/validate_graphify.py -> tools/graphify/validate_graphify.py`

## Hyperedges (group relationships)
- **Diagnóstico no painel: terminal, simulador e envio manual** — smartbird_manual, file_apps_web_index_html, apps_web_app, fact_simulador_do_painel_mantém_equipamento_separado_em_memória_e_substitui_transporte_de_comandos [EXTRACTED 1.00]
- **Percurso de comando, ACK e resposta** — smartbird_web, smartbird_broker, smartbird_esp, smartbird_mega [EXTRACTED 1.00]
- **Reposição por boia com reserva de origem e relé** — firmware_arduino_mega_hidratacao_cpp_firmware_arduino_mega_hidratacao, megapin_sensor_boia_agua, megapin_rele_bomba_agua, firmware_arduino_mega_reservatorios_cpp_firmware_arduino_mega_reservatorios [EXTRACTED 1.00]

## Communities (23 total, 1 thin omitted)

### Community 0 - "Painel web · 0"
Cohesion: 0.07
Nodes (91): active(), activeAlert(), actuatorIdle(), after(), apply(), available(), buttonText(), canActuate() (+83 more)

### Community 1 - "Estado_SB / arduino-mega · 1"
Cohesion: 0.05
Nodes (52): Arduino.h, math.h, Stream, loop(), setup(), houveOverflowComunicacao(), inicializarComunicacao(), portaComunicacao() (+44 more)

### Community 2 - "documento-mestre / Landing page · 2"
Cohesion: 0.06
Nodes (7): Broker MQTT EMQX, ESP8266 NodeMCU, Landing page, Comando JSON manual, Arduino Mega 2560, RTC I²C · modelo físico a confirmar, Painel de controle web

### Community 3 - "Protocolo / protocolo-comunicacao · 3"
Cohesion: 0.10
Nodes (37): stdlib.h, JsonDocument, JsonObject, JsonVariantConst, adicionarAgenda(), adicionarRecipientes(), adicionarReservatorio(), anoBissexto() (+29 more)

### Community 4 - "Ponte ESP8266 / esp8266 · 4"
Cohesion: 0.07
Nodes (36): ArduinoJson.h, ESP8266WiFi.h, PubSubClient.h, SoftwareSerial.h, string.h, WiFiClientSecure.h, byte, adicionarNaFila() (+28 more)

### Community 5 - "Persistencia / arduino-mega · 5"
Cohesion: 0.07
Nodes (42): EEPROM.h, stddef.h, aplicarSnapshot(), calcularCRC32(), carregarDadosPersistidos(), ConfiguracoesPersistidas, agendaAlimentacao, agendaHidratacao (+34 more)

### Community 6 - "Estado_SB / Tempo · 6"
Cohesion: 0.08
Nodes (42): Adafruit_I2CDevice.h, DateTime, concluirAgendamento(), processarAgendamentos(), AgendaDiaria, horarios, quantidadeHorarios, EstadoExecucao (+34 more)

### Community 7 - "Validador Graphify · 7"
Cohesion: 0.16
Nodes (29): collections, importlib_metadata, json, os, pathlib, re, shutil, subprocess (+21 more)

### Community 8 - "Workflow experimental / README · 8"
Cohesion: 0.08
Nodes (21): jobs, validate, name, on, workflow_dispatch, permissions, contents, if (+13 more)

### Community 9 - "Estado_SB / Interface · 9"
Cohesion: 0.11
Nodes (21): DadosSistema, agendaAlimentacao, agendaHidratacao, alimentacao, conectividadeRecebida, configuracaoAlimentacao, configuracaoHidratacao, configuracaoManutencao (+13 more)

### Community 10 - "Interface / Hardware_SB · 10"
Cohesion: 0.16
Nodes (17): LiquidCrystal_I2C.h, RTClib.h, stdio.h, Wire.h, atualizarBuzzer(), atualizarInterface(), inicializarInterface(), lerBotao() (+9 more)

### Community 11 - "Estado_SB · 11"
Cohesion: 0.13
Nodes (15): DadosHidratacao, bombaLigada, estado, estadoRecipiente, ultimaExecucaoMs, EstadoHidratacao, ABASTECENDO, AGUARDANDO (+7 more)

### Community 12 - "Alimentacao / Hardware_SB · 12"
Cohesion: 0.23
Nodes (12): HX711.h, Servo.h, atualizarAlimentacao(), calibrarBalanca(), cancelarAlimentacao(), fecharComporta(), inicializarAlimentacao(), iniciarAlimentacao() (+4 more)

### Community 13 - "Estado_SB · 13"
Cohesion: 0.17
Nodes (12): DadosAlimentacao, comportaAberta, estado, leituraValida, pesoAtualGramas, ultimaExecucaoMs, EstadoAlimentacao, AGUARDANDO (+4 more)

### Community 14 - "Estado_SB · 14"
Cohesion: 0.18
Nodes (10): DadosManutencao, alertaAtivo, limpezaPendente, limpezaRegistrada, ultimaLimpezaEpoch, EstadoSistema, ALERTA, ERRO (+2 more)

### Community 15 - "Interface · 15"
Cohesion: 0.43
Nodes (8): desenharConectividade(), desenharHome(), desenharManutencao(), desenharPotinhos(), desenharProximaAcao(), desenharReservatorios(), desenharTela(), escreverLinha()

### Community 16 - "Interface · 16"
Cohesion: 0.25
Nodes (8): ModoMenu, CONFIRMAR_HORARIO, CONFIRMAR_LIMPEZA, EDITAR_HORARIO, LISTA_HORARIOS, MENSAGEM, MODULO_AGENDA, NENHUM

### Community 17 - "Interface · 17"
Cohesion: 0.43
Nodes (7): agendaSelecionada(), bip(), confirmarEdicao(), desenharMenu(), iniciarEdicao(), mostrarMensagem(), tratarBotoes()

### Community 18 - "Interface · 18"
Cohesion: 0.29
Nodes (6): Botao, estadoEstavel, leituraAnterior, pino, pressionado, ultimaMudanca

### Community 19 - "Interface · 19"
Cohesion: 0.29
Nodes (7): Tela, CONECTIVIDADE, HOME, MANUTENCAO, POTINHOS, PROXIMA_ACAO, RESERVATORIOS

### Community 20 - "Estado_SB · 20"
Cohesion: 0.50
Nodes (4): ConfiguracaoAlimentacao, fatorCalibracao, pesoAlvoGramas, tempoMaximoMs

### Community 21 - "Interface · 21"
Cohesion: 0.67
Nodes (3): ModuloAgenda, ALIMENTACAO, HIDRATACAO

## Knowledge Gaps
- **166 isolated node(s):** `name`, `workflow_dispatch`, `contents`, `runs-on`, `timeout-minutes` (+161 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 188 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **1 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `DadosSistema` connect `Estado_SB / Interface · 9` to `Estado_SB / arduino-mega · 1`, `Estado_SB / Tempo · 6`, `Estado_SB · 11`, `Estado_SB · 13`, `Estado_SB · 14`, `Estado_SB · 20`?**
  _High betweenness centrality (0.013) - this node is a cross-community bridge._
- **Are the 6 inferred relationships involving `processarMensagem()` (e.g. with `iniciarAlimentacao()` and `iniciarHidratacao()`) actually correct?**
  _`processarMensagem()` has 6 INFERRED edges - model-reasoned connections that need verification._
- **What connects `name`, `workflow_dispatch`, `contents` to the rest of the system?**
  _166 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Painel web · 0` be split into smaller, more focused modules?**
  _Cohesion score 0.06611759322809425 - nodes in this community are weakly interconnected._
- **Should `Estado_SB / arduino-mega · 1` be split into smaller, more focused modules?**
  _Cohesion score 0.05123456790123457 - nodes in this community are weakly interconnected._
- **Should `documento-mestre / Landing page · 2` be split into smaller, more focused modules?**
  _Cohesion score 0.05541346973572037 - nodes in this community are weakly interconnected._
- **Should `Protocolo / protocolo-comunicacao · 3` be split into smaller, more focused modules?**
  _Cohesion score 0.09863945578231292 - nodes in this community are weakly interconnected._