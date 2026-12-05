# SmartBird

> **"Mais que automatizar tarefas, queremos tornar o cuidado mais inteligente."**

SmartBird é um projeto acadêmico de automação e monitoramento para aves domésticas, desenvolvido com foco em sistemas embarcados, Internet das Coisas (IoT) e desenvolvimento web.

O sistema combina um **Arduino Mega 2560** responsável pelo controle local e um **ESP8266** responsável pela conectividade, permitindo alimentação automática, monitoramento dos reservatórios, controle de hidratação e acompanhamento remoto por meio de um painel web.

## Principais Funcionalidades

- Alimentação automática e manual
- Controle de hidratação
- Monitoramento dos níveis de água e ração
- Alertas de limpeza e manutenção
- Comunicação MQTT via internet
- Painel web para acompanhamento remoto
- Funcionamento local mesmo sem conexão com a rede

## Arquitetura

```text
Painel Web
    │
    ▼
EMQX Cloud
    │
    ▼
ESP8266
    │ UART
    ▼
Arduino Mega 2560
    │
Sensores e Atuadores
```

## Tecnologias

- Arduino Mega 2560
- ESP8266
- MQTT
- EMQX Cloud
- JSON
- HTML, CSS e JavaScript
- RTC DS3231
- Sensores Ultrassônicos
- Servo Motor

## Navegação do repositório

| Componente | Entrada | Guia |
| --- | --- | --- |
| Painel de controle | [apps/web/index.html](apps/web/index.html) | [Execução e diagnóstico](apps/web/README.md) |
| Landing page | [apps/landing-page/index.html](apps/landing-page/index.html) | [Recursos e publicação](apps/landing-page/README.md) |
| Controle local | [Sketch do Arduino Mega](firmware/arduino-mega/arduino-mega.ino) | [Dependências e bancada](firmware/arduino-mega/README.md) |
| Ponte MQTT/UART | [Sketch do ESP8266](firmware/esp8266/esp8266.ino) | [Preparação e conexão](firmware/esp8266/README.md) |

Consulte a [arquitetura](docs/arquitetura.md), a [pinagem](docs/pinagem.md) e o [contrato de comunicação](docs/protocolo-comunicacao.md) antes de alterar uma interface entre componentes.

O [validador experimental](tools/graphify/validate_graphify.py) compara o grafo oficial com um candidato em clone descartável. O workflow manual **Graphify — Validation Test** disponibiliza o resultado como artefato para revisão. O [mapa de caminhos](tools/graphify/repository-paths.json) relaciona as referências anteriores à estrutura atual.

## Objetivo

Desenvolver uma solução inteligente capaz de automatizar tarefas de alimentação e hidratação, melhorar o monitoramento da rotina da ave e demonstrar a integração entre hardware, software e computação em nuvem.

---

Projeto desenvolvido para fins acadêmicos.
