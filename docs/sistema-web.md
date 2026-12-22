# Sistema web — painel de controle e apresentação

O painel é um cliente MQTT executado no navegador. Ele apresenta o último estado recebido, permite editar horários e envia pedidos ao Mega por meio do broker e da ponte. A landing page apresenta o projeto ao público e contém links para o painel publicado. As duas aplicações têm diretórios e publicações independentes.

[Arquivos](#arquivos-e-inicialização) · [Mensagens](#do-clique-à-resposta) · [Configuração](#agendas-e-configuração) · [Diagnóstico](#diagnóstico-e-simulador) · [Execução](#execução-publicação-e-acesso)

## Arquivos e inicialização

O [HTML](../apps/web/index.html) estrutura login, dashboard, agenda, configurações, histórico, diagnóstico e diálogos. O [CSS](../apps/web/style.css) define apresentação e adaptação à largura da tela. O [JavaScript](../apps/web/app.js) reúne controladores e renderização sem framework. Paho MQTT 1.0.1 provê o cliente WSS e Font Awesome 6.5.1 fornece ícones via CDN.

Na montagem da interface, `UIController` prepara os controles, associa eventos e restaura os dados de conexão lembrados. O formulário solicita conta do broker, domínio, porta, caminho e ID do equipamento. `mqtt_client` cria um ID aleatório de cliente e só considera a sessão on-line após assinatura do tópico de estado. A cada conexão, inclusive após uma queda, `initialize()` sincroniza o relógio do equipamento com a hora do dispositivo e consulta status, telemetria, agenda e identificação. A fila envia um comando por vez. Se um deles ficar sem resposta, os seguintes são cancelados e podem ser repetidos pelos controles da tela.

| Componente de `app.js` | Responsabilidade |
| --- | --- |
| `AppState` | Mantém sessão, conexão, equipamento, histórico e tela atual. O equipamento reúne reservas, potes, estado, agenda, rascunhos e configurações confirmadas na sessão. |
| `command_service` | Valida ações, evita pedidos pendentes da mesma ação, gera IDs de três dígitos livres entre os pendentes e publica um comando por vez. |
| `response_handler` | Verifica versão, origem e ID. Resolve ACK, erro ou resposta final e encaminha os dados para a função da ação. |
| `telemetry_handler` e `event_handler` | Atualizam leituras, validade e alertas, registram ocorrências e histórico para a interface. |
| `ScheduleManager`, `ScheduleTimeline` e `ConfigManager` | Separam edição de horários, visualização temporal e validação dos formulários. |
| `UIController`, `ToastService` e `ModalService` | Desenham indicadores e leituras, apresentam erros e pedem confirmação de operações. |
| `TerminalLogger` e `mock_simulator` | Exibem tráfego e exercitam respostas e cenários de teste em memória. |

## Do clique à resposta

1. Um controle cria `action` e `data`. Para um acionamento manual, a interface verifica disponibilidade, ciclo em andamento e, na alimentação, condições de segurança com base nas leituras conhecidas.
2. O serviço enfileira a solicitação, monta o envelope do [protocolo](protocolo-comunicacao.md) e publica em `comandos`. Só há um comando ativo à espera de ACK ou resposta. Timeout, perda de conexão e rejeição são apresentados ao usuário.
3. Ao receber no tópico `status`, o cliente descarta mensagens retidas e exige `v: "1.0"` e `source: "arduino"`. Telemetria atualiza os cartões sem ID. Para comandos, a mensagem precisa corresponder ao ID ativo.
4. Ao perder a conexão, a interface invalida a atualidade dos dados reais, marca agenda conhecida como desatualizada e cancela comandos. Após uma sessão estabelecida, a reconexão usa espera crescente de 2 a 30 s. Atualizar o dashboard solicita `get_status` e `get_telemetry`.
5. Com o broker conectado, 150 s sem novas leituras marcam as medições como desatualizadas, limpam os estados e bloqueiam a alimentação manual. A próxima telemetria restaura as leituras e o painel solicita o status geral.

**Acionamentos manuais.** Para `feed_manual` e `water_manual` o Mega retorna `result: "started"`, que confirma apenas o início. O painel mostra o módulo em operação e `cycle_monitor` aguarda uma leitura que indique o término ou a falha. Se a telemetria periódica não chegar antes, ele consulta o equipamento após o tempo máximo do ciclo. A espera é intencional, pois uma resposta longa ocupa a serial do Mega e poderia atrasar o fechamento da comporta.

## Agendas e configuração

A tela de agenda trabalha com duas listas diárias e edições em passos de meia hora. Carregue os horários do equipamento para editar uma base conhecida. `set_schedule` envia as duas listas juntas. `remove_schedule` identifica módulo e horário. Uma confirmação de remoção pode marcar a cópia da agenda como desatualizada, exigindo nova consulta.

O Mega recusa uma agenda desabilitada que contenha horários. Ao pausar um módulo, o painel envia a lista vazia e guarda os horários em memória para reativá-los. Sair ou recarregar a página descarta essa cópia.

O formulário de alimentação contém os dois parâmetros que o Mega grava, `target_weight_g` e `max_duration_ms`, e **Salvar configuração** os envia juntos. O Mega aceita peso entre 1 e 500 g e duração entre 1000 e 120000 ms, com o módulo disponível e gravação bem-sucedida. As referências dos reservatórios e o intervalo de limpeza são definidos no firmware. Os valores iniciais do formulário são referências locais. Não existe consulta da configuração completa no protocolo.

A hidratação permite acompanhar a boia, solicitar o ciclo e configurar horários. O Mega recusa a configuração remota de parâmetros de bombeamento. A reposição automática segue a boia mesmo sem horário cadastrado.

## Diagnóstico e simulador

O terminal mostra direção, hora, transporte, tópico e JSON de até 250 entradas. Comece por `get_system_info` e compare o ID da publicação, ACK e resposta. O envio manual valida as ações e os campos aceitos pela interface. As mensagens de evento suportadas na tela e os cenários de falha simulados podem ter cobertura maior que o firmware.

Depois de entrar no painel, habilite o simulador em **Diagnóstico** quando não houver comando pendente. O simulador guarda o equipamento real, cria outro estado em memória e desvia os comandos para respostas locais. A faixa “Simulador ativo” identifica a sessão. Ao sair, restaura o equipamento anterior e invalida a atualidade das leituras. A troca chama a rotina de sincronização e consultas se o serviço estiver disponível. Um cenário simulado testa o cliente, sem demonstrar Wi-Fi da ponte, UART, acionamento, calibração ou persistência do Mega.

## Execução, publicação e acesso

Publique os arquivos estáticos de `apps/web` em HTTPS. Na Vercel, configure esse diretório como raiz do projeto do painel e `apps/landing-page` como raiz do site de apresentação. Faça o teste de login e assinatura a partir do endereço efetivamente publicado. Os READMEs descrevem o teste local e as verificações de publicação. [Painel](../apps/web/README.md) · [Landing page](../apps/landing-page/README.md)

A opção **Lembrar configurações da gaiola neste dispositivo** guarda o endereço WSS e o ID da gaiola. O painel usa as credenciais em memória durante a sessão. Consulte o [guia do painel](../apps/web/README.md#acesso-à-gaiola) para os detalhes de acesso e a matriz de permissões que o broker deve aplicar.
