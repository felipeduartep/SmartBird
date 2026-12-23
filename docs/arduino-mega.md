# Arduino Mega 2560 — controle local

O Mega decide se uma operação pode começar, lê os sensores e controla a comporta e a bomba. Agenda, manutenção e interface física continuam no controlador durante uma interrupção da rede. O ESP8266 entrega pedidos ao mesmo despachante usado nas consultas de estado.

[Ciclo](#ciclo-de-controle) · [Módulos](#mapa-dos-módulos) · [Sensores e atuadores](#sensores-e-atuadores) · [Tempo e persistência](#tempo-manutenção-e-persistência) · [Diagnóstico](#comunicação-e-diagnóstico)

## Ciclo de controle

O [sketch](../firmware/arduino-mega/arduino-mega.ino) delega `setup()` a `inicializarControle()` e `loop()` a `atualizarControle()`. Os cabeçalhos expõem as interfaces entre unidades de compilação. Os arquivos `.cpp` mantêm os detalhes de cada dispositivo, como temporizadores, índices de agenda e estado de transmissão.

1. O controle define referências padrão dos reservatórios e tenta restaurar a EEPROM. Os módulos já recebem a configuração recuperada.
2. Inicializa ultrassônicos, balança/servo, boia/relé, relógio, manutenção, porta de comunicação e painel físico. A comporta recebe comando de fechamento e o relé inicia desligado. A leitura inicial da boia já pode pedir reposição.
3. Em cada volta, avança a telemetria em transmissão e busca uma linha serial. Se uma mensagem chegou durante a transmissão periódica, aguarda o fim do JSON antes de começar a responder.
4. Atualiza reservatórios, alimentação, hidratação e manutenção. Processa as agendas, calcula o estado geral e atualiza a interface. As decisões usam o último valor disponível de cada sensor. Nem todos são amostrados em todas as voltas.

## Mapa dos módulos

Os módulos abaixo têm cabeçalho homônimo, exceto os cabeçalhos de definições e o sketch. O caminho de cada leitura pode ser seguido da entrada física, passando por `DadosSistema`, até o LCD ou o JSON.

| Implementação | Entrada, operação central e saída | Estado e dependências |
| --- | --- | --- |
| [Estado_SB.h](../firmware/arduino-mega/Estado_SB.h) e [Hardware_SB.h](../firmware/arduino-mega/Hardware_SB.h) | Definem tipos, limites, valores iniciais e nomes dos pinos | `DadosSistema` reúne configuração e medição de cada módulo, agendas, flags de RTC/conectividade e estado geral. |
| [Controle_SB.cpp](../firmware/arduino-mega/Controle_SB.cpp) | `inicializarControle` prepara o hardware. `atualizarControle` combina entradas seriais, leituras e tempo. `processarAgendamentos` encaminha ocorrências | Coordena módulos por referência a `DadosSistema`. Distingue falha de inicialização, erro de módulo e alertas. |
| [Reservatorios.cpp](../firmware/arduino-mega/Reservatorios.cpp) | `atualizarReservatorios` dispara TRIG, mede ECHO e converte distância em nível | Atualiza distância, percentual, validade e nível baixo para cada origem. Hidratação consulta a reserva de água. |
| [Alimentacao.cpp](../firmware/arduino-mega/Alimentacao.cpp) | `iniciarAlimentacao` admite o pedido. `atualizarAlimentacao` lê peso e comanda abertura/fechamento | Usa HX711, Servo, alvo, calibração e tempo máximo. Expõe leitura válida, peso, estado e comando da comporta. |
| [Hidratacao.cpp](../firmware/arduino-mega/Hidratacao.cpp) | `atualizarHidratacao` lê a boia, verifica a origem e aciona o relé. `iniciarHidratacao` também recebe pedidos explícitos | Registra estado do pote, comando da bomba e falha por tempo. O agendador pode acompanhar um enchimento já iniciado. |
| [Tempo.cpp](../firmware/arduino-mega/Tempo.cpp) | `obterDataHora` e `ajustarDataHora` leem/gravam registradores do RTC via Wire. `verificarAgendamentos` identifica ocorrências | Usa `DateTime` da RTClib, duas `AgendaDiaria` e registros de execução e pendência. O controle registra a conclusão. |
| [Manutencao.cpp](../firmware/arduino-mega/Manutencao.cpp) | `atualizarManutencao` compara a hora com a última limpeza. `confirmarLimpeza` grava o novo marco | Atualiza alerta e pendência. Depende do RTC e de persistência para confirmar. |
| [Persistencia.cpp](../firmware/arduino-mega/Persistencia.cpp) | `carregarDadosPersistidos` e `salvarDadosPersistidos` transportam um subconjunto de `DadosSistema` entre RAM e EEPROM | Valida versão, integridade e limites antes de aplicar o registro. Interface e protocolo usam o resultado da escrita. |
| [Comunicacao.cpp](../firmware/arduino-mega/Comunicacao.cpp) | `receberMensagem` acumula bytes até LF. `houveOverflowComunicacao` sinaliza excesso | Entrega ao controle uma linha válida até a próxima leitura. O [seletor da porta](../firmware/arduino-mega/Comunicacao.h) define Serial1 ou USB de bancada. |
| [Protocolo.cpp](../firmware/arduino-mega/Protocolo.cpp) | `processarMensagem` valida JSON e aciona módulos. `atualizarEnvioTelemetria` libera a saída serial por partes | ArduinoJson transforma o estado em ACK, resposta, erro ou amostra periódica. O despachante aplica as regras de cada ação. |
| [Interface.cpp](../firmware/arduino-mega/Interface.cpp) | `atualizarInterface` lê botões com debounce, atualiza LCD 16×2, LEDs e bipes | Consulta estados compartilhados. Edição de horários passa por Tempo e EEPROM. Confirmação de limpeza passa por Manutencao. |

## Sensores e atuadores

**Reservas.** O controle inicia com referências cheio/vazio de 5/35 cm para ração e 5/30 cm para água, com nível mínimo de 20%. São parâmetros de software. O cálculo é `100 × (vazio − distância) / (vazio − cheio)`, limitado a 0–100%. Uma leitura inválida preserva os números anteriores como histórico e desmarca a validade. O nível é baixo quando o percentual é menor ou igual ao limite. O módulo separa os disparos para reduzir interferência acústica. O intervalo nominal de leitura é 2 s e `pulseIn` aguarda eco por até 25 ms. Isso introduz latência num laço predominantemente cooperativo.

**Ração.** O boot espera até 5 s pelo HX711 e faz tara com dez amostras. O pote e sua carga nesse instante definem o zero. O padrão de fábrica em RAM é alvo de 0 g, fator −1032,96 e duração de 15 s. Precisa haver alvo positivo antes da primeira distribuição. Durante o ciclo, o firmware verifica o tempo mesmo se a balança parar de responder. A cada intervalo de 250 ms, tenta obter peso. Com o alvo alcançado fecha a 45° e registra conclusão. Abaixo do alvo abre a 0°. Peso inválido ou timeout fecha a comporta e marca erro. O módulo em si verifica a balança e o alvo; as verificações adicionais do painel para início manual não são intertravamentos universais do firmware.

**Água.** O contato fechado para GND indica nível baixo. O módulo verifica a origem, liga o relé em nível alto e acompanha a boia nas voltas seguintes. Pote adequado desliga a saída. Perda da origem interrompe o bombeamento. O limite padrão é 15 s. Ao esgotá-lo, o bloqueio persiste enquanto o nível continua baixo e é liberado quando a entrada volta a indicar nível adequado. Uma desconexão da boia pode produzir essa mesma leitura.

## Tempo, manutenção e persistência

Há até quatro horários ativos em cada agenda diária. Tempo valida o horário e evita duplicatas por módulo. Controle acompanha alimentação ou hidratação em andamento e registra conclusão ou recusa. Um pote de água adequado satisfaz um horário sem ligar a bomba. O agendador evita reproduzir uma sequência de horários atravessados por um salto de relógio superior a 120 s. Os resultados de execução têm duração limitada à RAM. Após reiniciar, confira hora e agenda no equipamento.

O RTC responde em `0x68` e compartilha o barramento com o LCD em `0x27`. Os nomes DS1307 e DS3231 aparecem na história do projeto. O código trabalha com registradores e componentes de hora local. Identificar o modelo requer inspeção do módulo. O lembrete inicia pendente até a primeira confirmação. O intervalo padrão é 172800 s (48 h). Um RTC sem leitura ou uma data anterior à última limpeza impede o avanço normal da comparação.

A EEPROM alterna dois slots com identificação, versão de layout 1, sequência e CRC32. A escrita invalida o destino e grava o identificador por último. No boot escolhe o registro válido mais recente. São persistidos alvo, calibração, tempos máximos, referências de nível, limite mínimo, intervalo e marco de limpeza e horários ativos. Leituras, acionamentos e pendências de execução são transitórios. Com EEPROM inválida, prevalecem os padrões em RAM. Ao falhar uma alteração pela interface ou por comando de configuração, o fluxo correspondente recupera os valores anteriores.

## Comunicação e diagnóstico

O modo padrão usa Serial1 a 9600 baud com a ponte, mantendo a USB de diagnóstico a 115200. Cada mensagem ocupa uma linha de até 1024 bytes de JSON. Para seguir um acionamento, observe a linha recebida, o ACK, a resposta com o mesmo ID e a telemetria posterior. A resposta `started` confirma o início lógico. A saída do relé também pode estar ativa sem vazão real.

O estado geral dá precedência a falha de inicialização ou erro de módulo. Falta de RTC, reserva baixa/inválida ou lembrete ativo podem gerar alerta. O LCD distingue estado recebido da ponte e estado desconhecido. A ponte informa quedas de rede, mas a última indicação permanece se o ESP desligar. Para ligar instrumentos ou gravar placas, consulte a [pinagem](pinagem.md), o [manual de montagem](manual-montagem.md) e o [README de compilação](../firmware/arduino-mega/README.md). Para nomes de campos e respostas, use o [protocolo](protocolo-comunicacao.md).
