
// =============================================================
// SMARTBIRD - FIRMWARE ESP8266 V2.4
// Ponte transparente Wi-Fi / MQTT / UART
// Versao simplificada com fila de JSONs
// =============================================================

#include <ArduinoJson.h>
#include <ESP8266WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <SoftwareSerial.h>
#include <string.h>

// =============================================================
// 1. CONFIGURACOES WI-FI
// =============================================================

const char* ssid = "NOME-DO-WIFI";
const char* password = "SENHA-DO-WIFI";

// =============================================================
// 2. CONFIGURACOES MQTT - EMQX
// =============================================================

const char* mqtt_server =
    "URL-DO-BROKER";

const int mqtt_port = 8883;

const char* mqtt_user = "USUARIO-DO-MQTT";
const char* mqtt_pass = "SENHA-DO-MQTT";

const char* topico_comandos =
    "smartbird/gaiola01/comandos";

const char* topico_status =
    "smartbird/gaiola01/status";

// =============================================================
// 3. OBJETOS DE COMUNICACAO
// =============================================================

WiFiClientSecure espClient;
PubSubClient client(espClient);

// RX = D5 (GPIO14)
// TX = D6 (GPIO12)
SoftwareSerial portaMega(14, 12);

// Mesma velocidade configurada no Arduino Mega
const uint32_t UART_BAUD = 9600;

// =============================================================
// 4. BUFFER E FILA DE JSONS
// =============================================================

// Tamanho maximo de um JSON
const size_t MAX_JSON = 1024;

// Quantidade maxima de JSONs aguardando envio
const uint8_t TAMANHO_FILA = 3;

// Buffer que monta a mensagem ate encontrar '\n'
char bufferUART[MAX_JSON + 1];
size_t posicaoUART = 0;

bool descartando = false;
unsigned long ultimaAtividadeUART = 0;

// Copia o comando enquanto o payload do PubSubClient ainda e valido.
uint8_t bufferComando[MAX_JSON];
size_t tamanhoComandoPendente = 0;

// Inicio da ultima consulta ao broker que nao trouxe mensagem. Um comando
// recebido depois disso nao pode ser mais antigo que este instante.
unsigned long ultimaConsultaMQTTVazia = 0;
unsigned long referenciaComandoPendente = 0;
bool mensagemMQTTRecebida = false;

// Cada posicao guarda um JSON completo
struct Mensagem {
  char json[MAX_JSON + 1];
  uint16_t tamanho;
  bool exibida;
  bool telemetriaPeriodica;
};

Mensagem fila[TAMANHO_FILA];

uint8_t inicioFila = 0;
uint8_t fimFila = 0;
uint8_t quantidadeFila = 0;

// Mensagem de erro pendente para o Monitor Serial
const char* avisoUART = nullptr;

// =============================================================
// 5. TEMPORIZACOES
// =============================================================

const unsigned long INTERVALO_MQTT = 5000;
const unsigned long INTERVALO_WIFI = 10000;
const unsigned long SILENCIO_UART = 150;
const unsigned long ESPERA_INICIO_RESPOSTA_UART = 500;
const unsigned long TIMEOUT_UART = 3000;
const unsigned long INTERVALO_TELEMETRIA = 60000;
const unsigned long TIMEOUT_TELEMETRIA = 3000;
const unsigned long ESPERA_FALHA_ENVIO_TELEMETRIA = 5000;

// Mesmas fases e limites de espera da aplicacao Web.
const unsigned long TIMEOUT_ACK_COMANDO = 5000;
const unsigned long TIMEOUT_RESPOSTA_COMANDO = 15000;

// O painel desiste do ACK em 5 s. Um comando que esperou mais que este limite
// e descartado, para nao acionar o equipamento depois da desistencia.
const unsigned long VALIDADE_COMANDO = 3500;

enum class TransacaoUART : uint8_t {
  LIVRE, AGUARDANDO_ACK, AGUARDANDO_RESPOSTA, AGUARDANDO_TELEMETRIA
};

TransacaoUART transacaoUART = TransacaoUART::LIVRE;
String idComandoUART;
unsigned long inicioEsperaUART = 0;
unsigned long ultimaSolicitacaoTelemetria = 0;
unsigned long ultimaFalhaEnvioTelemetria = 0;
bool houveFalhaEnvioTelemetria = false;

unsigned long silencioNecessarioUART = SILENCIO_UART;
unsigned long ultimaTentativaMQTT = 0;
unsigned long ultimaTentativaWiFi = 0;
unsigned long ultimaFalhaPublicacao = 0;

bool primeiraTentativaMQTT = true;

// Ultimo estado de rede informado ao Mega. Um novo envio ocorre
// somente quando o Wi-Fi ou o MQTT muda de estado.
bool conectividadeInformada = false;
bool wifiInformado = false;
bool mqttInformado = false;

// =============================================================
// 6. VERIFICACAO BASICA DO JSON
// =============================================================

// Verifica delimitadores e aspas.
// Nao substitui um parser JSON completo.

bool jsonIntegro(const char* json, size_t tamanho) {

  if (tamanho < 2 ||
      json[0] != '{' ||
      json[tamanho - 1] != '}') {
    return false;
  }

  char pilha[32];
  uint8_t profundidade = 0;

  bool dentroString = false;
  bool escape = false;

  for (size_t i = 0; i < tamanho; i++) {

    unsigned char c = (unsigned char)json[i];

    if (c < 32) return false;

    if (dentroString) {

      if (escape) {
        escape = false;
      } else if (c == '\\') {
        escape = true;
      } else if (c == '"') {
        dentroString = false;
      }

      continue;
    }

    if (c == '"') {
      dentroString = true;

    } else if (c == '{' || c == '[') {

      if (profundidade >= sizeof(pilha)) {
        return false;
      }

      pilha[profundidade++] =
          (c == '{') ? '}' : ']';

    } else if (c == '}' || c == ']') {

      if (profundidade == 0 ||
          pilha[profundidade - 1] != c) {
        return false;
      }

      profundidade--;
    }
  }

  return !dentroString &&
         !escape &&
         profundidade == 0;
}

// Inspeciona somente o envelope para coordenar a UART. A fila recebe o JSON original.
bool lerCabecalho(JsonDocument& cabecalho, const char* json, size_t tamanho) {
  JsonDocument filtro;
  filtro["v"] = true;
  filtro["type"] = true;
  filtro["source"] = true;
  filtro["id"] = true;
  filtro["status"] = true;
  return !deserializeJson(cabecalho, json, tamanho, DeserializationOption::Filter(filtro));
}

bool registrarRespostaUART(const char* json, size_t tamanho) {
  JsonDocument cabecalho;
  if (!lerCabecalho(cabecalho, json, tamanho) ||
      strcmp(cabecalho["v"] | "", "1.0") != 0 ||
      strcmp(cabecalho["source"] | "", "arduino") != 0) {
    return false;
  }

  const char* tipo = cabecalho["type"] | "";
  if (strcmp(tipo, "telemetry") == 0 && cabecalho["id"].isNull()) {
    if (transacaoUART == TransacaoUART::AGUARDANDO_TELEMETRIA) {
      transacaoUART = TransacaoUART::LIVRE;
    }
    return true;
  }

  if ((transacaoUART == TransacaoUART::AGUARDANDO_ACK ||
       transacaoUART == TransacaoUART::AGUARDANDO_RESPOSTA) &&
      idComandoUART == (cabecalho["id"] | "")) {
    const char* status = cabecalho["status"] | "";
    const bool aguardandoAck = transacaoUART == TransacaoUART::AGUARDANDO_ACK;
    const bool ack = strcmp(tipo, "ack") == 0;
    const bool respostaFinal = strcmp(tipo, "response") == 0 &&
        (strcmp(status, "success") == 0 || strcmp(status, "failure") == 0);

    if (ack && aguardandoAck && strcmp(status, "accepted") == 0) {
      inicioEsperaUART = millis();
      transacaoUART = TransacaoUART::AGUARDANDO_RESPOSTA;
    } else if (respostaFinal || strcmp(tipo, "error") == 0 ||
               (ack && aguardandoAck && strcmp(status, "rejected") == 0)) {
      transacaoUART = TransacaoUART::LIVRE;
    }
  }
  return false;
}

void atualizarTimeoutTransacaoUART() {
  if (transacaoUART == TransacaoUART::LIVRE) return;

  unsigned long limite = TIMEOUT_TELEMETRIA;
  if (transacaoUART == TransacaoUART::AGUARDANDO_ACK) limite = TIMEOUT_ACK_COMANDO;
  if (transacaoUART == TransacaoUART::AGUARDANDO_RESPOSTA) limite = TIMEOUT_RESPOSTA_COMANDO;

  if (millis() - inicioEsperaUART >= limite) {
    transacaoUART = TransacaoUART::LIVRE;
    avisoUART = "[UART] Timeout de resposta do Mega.";
  }
}

// =============================================================
// 7. ADICIONAR JSON COMPLETO NA FILA
// =============================================================

void adicionarNaFila(const char* json, size_t tamanho, bool telemetriaPeriodica) {

  if (quantidadeFila >= TAMANHO_FILA) {
    avisoUART = "[UART] Fila cheia! JSON descartado.";
    return;
  }

  Mensagem &msg = fila[fimFila];

  memcpy(msg.json, json, tamanho);
  msg.json[tamanho] = '\0';

  msg.tamanho = tamanho;
  msg.exibida = false;
  msg.telemetriaPeriodica = telemetriaPeriodica;

  fimFila = (fimFila + 1) % TAMANHO_FILA;
  quantidadeFila++;
}

// =============================================================
// 8. RECEBER DADOS DO ARDUINO MEGA
// =============================================================

// Recebe continuamente.
// Um JSON so e colocado na fila depois de encontrar '\n'.
// Nenhuma publicacao MQTT acontece dentro desta funcao.

void lerDadosDoMega() {

  if (portaMega.overflow()) {
    posicaoUART = 0;
    descartando = true;
    avisoUART = "[UART] Overflow de recepcao!";
  }

  while (portaMega.available() > 0) {

    int recebido = portaMega.read();

    if (recebido < 0) break;

    char caractere = (char)recebido;

    ultimaAtividadeUART = millis();
    silencioNecessarioUART = SILENCIO_UART;

    // FINAL DA MENSAGEM
    if (caractere == '\n') {

      if (!descartando && posicaoUART > 0) {

        bufferUART[posicaoUART] = '\0';

        if (jsonIntegro(bufferUART, posicaoUART)) {

          const bool telemetriaPeriodica = registrarRespostaUART(bufferUART, posicaoUART);
          adicionarNaFila(bufferUART, posicaoUART, telemetriaPeriodica);

        } else {

          avisoUART =
              "[UART] JSON incompleto ou invalido descartado.";
        }
      }

      // Preparar para o proximo JSON
      posicaoUART = 0;
      descartando = false;

      continue;
    }

    // Descartar mensagem danificada
    if (descartando) continue;

    // Ignorar CR
    if (caractere == '\r') continue;

    // Montagem do JSON
    if (posicaoUART < MAX_JSON) {

      bufferUART[posicaoUART++] = caractere;

    } else {

      posicaoUART = 0;
      descartando = true;

      avisoUART =
          "[UART] JSON maior que o buffer!";
    }
  }

  // Verificar perda de bytes durante a leitura
  if (portaMega.overflow()) {
    posicaoUART = 0;
    descartando = true;
    avisoUART = "[UART] Overflow de recepcao!";
  }

  // Recuperar caso uma linha fique incompleta
  if ((posicaoUART > 0 || descartando) &&
      millis() - ultimaAtividadeUART >= TIMEOUT_UART) {

    posicaoUART = 0;
    descartando = false;

    avisoUART = "[UART] Timeout de mensagem!";
  }
}

// =============================================================
// 9. VERIFICAR SE A UART TERMINOU A TRANSMISSAO
// =============================================================

bool uartLivre() {

  if (portaMega.available() > 0) return false;

  if (posicaoUART > 0 || descartando) return false;

  return millis() - ultimaAtividadeUART >= silencioNecessarioUART;
}

// =============================================================
// 10. MOSTRAR JSON RECEBIDO NO MONITOR SERIAL
// =============================================================

// O JSON so e impresso depois que a UART estiver
// em repouso, reduzindo o risco de perda de bytes.

void mostrarJSONRecebido() {

  if (!uartLivre()) return;
  if (quantidadeFila == 0) return;

  Mensagem &msg = fila[inicioFila];

  if (msg.exibida) return;

  Serial.println();
  Serial.println("[UART MEGA -> ESP8266]");
  Serial.println(msg.json);

  msg.exibida = true;
}

// =============================================================
// 11. PUBLICAR JSON DA FILA NO MQTT
// =============================================================

// Publica uma mensagem por chamada.
// Respostas a comandos permanecem na fila ate a publicacao.

void publicarFila() {

  if (quantidadeFila == 0) return;
  if (!uartLivre()) return;

  Mensagem &msg = fila[inicioFila];
  const bool conectado = client.connected() &&
      (!msg.telemetriaPeriodica || WiFi.status() == WL_CONNECTED);
  if (!conectado && !msg.telemetriaPeriodica) return;

  if (ultimaFalhaPublicacao != 0 &&
      millis() - ultimaFalhaPublicacao < 1000) {
    return;
  }

  bool enviado = conectado && client.publish(
    topico_status,
    (const uint8_t*)msg.json,
    msg.tamanho,
    false
  );

  if (enviado || msg.telemetriaPeriodica) {

    if (enviado) {
      Serial.println("[MQTT] JSON enviado ao EMQX!");
    } else {
      avisoUART = "[MQTT] Telemetria descartada apos falha de publicacao.";
    }

    inicioFila = (inicioFila + 1) % TAMANHO_FILA;
    quantidadeFila--;

    ultimaFalhaPublicacao = 0;

  } else {

    avisoUART =
        "[MQTT] Falha na publicacao. JSON mantido na fila.";

    ultimaFalhaPublicacao = millis();
  }
}

// =============================================================
// 12. SITE -> ARDUINO MEGA
// =============================================================

void callback(char* topic, byte* payload,
              unsigned int length) {

  mensagemMQTTRecebida = true;

  if (strcmp(topic, topico_comandos) != 0) {
    return;
  }

  if (length == 0 || length > MAX_JSON) {
    Serial.println("[MQTT] Comando fora do limite!");
    return;
  }

  // Protocolo: um JSON por linha
  for (unsigned int i = 0; i < length; i++) {

    if (payload[i] == '\n' || payload[i] == '\r') {

      Serial.println("[MQTT] Comando com quebra de linha!");
      return;
    }
  }

  memcpy(bufferComando, payload, length);
  tamanhoComandoPendente = length;
  referenciaComandoPendente = ultimaConsultaMQTTVazia;
}

// Le uma mensagem do broker por chamada e registra quando nao havia nenhuma.
void consultarMQTT() {
  const unsigned long inicio = millis();
  mensagemMQTTRecebida = false;
  client.loop();
  if (!mensagemMQTTRecebida) ultimaConsultaMQTTVazia = inicio;
}

void enviarComandoPendente() {
  if (tamanhoComandoPendente == 0) return;

  if (millis() - referenciaComandoPendente >= VALIDADE_COMANDO) {
    tamanhoComandoPendente = 0;
    avisoUART = "[MQTT] Comando vencido descartado.";
    return;
  }

  // Publica as respostas anteriores antes de pedir outra. Cada comando
  // gera ACK e resposta, e a fila guarda somente tres mensagens.
  if (quantidadeFila != 0 ||
      transacaoUART != TransacaoUART::LIVRE || !uartLivre()) return;

  JsonDocument cabecalho;
  const bool cabecalhoValido =
      lerCabecalho(cabecalho, (const char*)bufferComando, tamanhoComandoPendente);
  if (cabecalhoValido &&
      strcmp(cabecalho["type"] | "", "telemetry_request") == 0) {
    tamanhoComandoPendente = 0;
    Serial.println("[MQTT] Solicitacao de telemetria reservada a ponte.");
    return;
  }
  idComandoUART = cabecalhoValido ? (cabecalho["id"] | "") : "";

  Serial.println();
  Serial.println("[MQTT -> MEGA] JSON recebido:");

  // Mostra o payload sem criar Strings adicionais
  Serial.write(bufferComando, tamanhoComandoPendente);
  Serial.println();

  Serial.println("[UART] Enviando para o Mega...");

  const size_t enviados = portaMega.write(bufferComando, tamanhoComandoPendente);
  const bool enviado = enviados == tamanhoComandoPendente &&
      portaMega.write((uint8_t)'\n') == 1;
  tamanhoComandoPendente = 0;
  ultimaAtividadeUART = millis();
  silencioNecessarioUART = ESPERA_INICIO_RESPOSTA_UART;

  if (enviado) {
    transacaoUART = TransacaoUART::AGUARDANDO_ACK;
    inicioEsperaUART = ultimaAtividadeUART;
    Serial.println("[UART] Envio concluido!");

  } else {

    Serial.println("[UART] Falha ao enviar comando!");
  }
}

void solicitarTelemetriaPeriodica() {
  const unsigned long agora = millis();
  if (agora - ultimaSolicitacaoTelemetria < INTERVALO_TELEMETRIA ||
      (houveFalhaEnvioTelemetria &&
       agora - ultimaFalhaEnvioTelemetria < ESPERA_FALHA_ENVIO_TELEMETRIA) ||
      tamanhoComandoPendente != 0 || quantidadeFila != 0 ||
      transacaoUART != TransacaoUART::LIVRE || !uartLivre() ||
      WiFi.status() != WL_CONNECTED || !client.connected()) {
    return;
  }

  const char mensagem[] =
      "{\"v\":\"1.0\",\"type\":\"telemetry_request\",\"source\":\"esp8266\"}\n";
  const size_t tamanho = sizeof(mensagem) - 1;
  const size_t enviados = portaMega.write((const uint8_t*)mensagem, tamanho);
  ultimaAtividadeUART = millis();
  silencioNecessarioUART = ESPERA_INICIO_RESPOSTA_UART;
  houveFalhaEnvioTelemetria = enviados != tamanho;
  if (houveFalhaEnvioTelemetria) {
    ultimaFalhaEnvioTelemetria = ultimaAtividadeUART;
    avisoUART = "[UART] Falha ao solicitar telemetria.";
    return;
  }

  ultimaSolicitacaoTelemetria = ultimaAtividadeUART;
  inicioEsperaUART = ultimaAtividadeUART;
  transacaoUART = TransacaoUART::AGUARDANDO_TELEMETRIA;
}

// =============================================================
// 13. ENVIAR ESTADO WI-FI/MQTT AO ARDUINO MEGA
// =============================================================

void enviarEstadoConectividade() {

  if (transacaoUART != TransacaoUART::LIVRE || !uartLivre()) return;

  bool wifiConectado = (WiFi.status() == WL_CONNECTED);
  bool mqttConectado = wifiConectado && client.connected();

  // Nao repete o status enquanto o estado da rede for o mesmo.
  if (conectividadeInformada && wifiConectado == wifiInformado &&
      mqttConectado == mqttInformado) return;

  // A linha completa cabe no buffer de recepcao de 64 bytes do Mega.
  const char* mensagem =
      mqttConectado ? "{\"v\":\"1.0\",\"type\":\"connectivity\",\"wifi\":true,\"mqtt\":true}" :
      wifiConectado ? "{\"v\":\"1.0\",\"type\":\"connectivity\",\"wifi\":true,\"mqtt\":false}" :
                      "{\"v\":\"1.0\",\"type\":\"connectivity\",\"wifi\":false,\"mqtt\":false}";
  const size_t tamanho = strlen(mensagem);

  size_t enviados = portaMega.write((const uint8_t*)mensagem, tamanho);
  size_t newlineEnviado = portaMega.write((uint8_t)'\n');
  ultimaAtividadeUART = millis();
  silencioNecessarioUART = SILENCIO_UART;

  if (enviados == tamanho && newlineEnviado == 1) {
    conectividadeInformada = true;
    wifiInformado = wifiConectado;
    mqttInformado = mqttConectado;
  }
}

// =============================================================
// 14. INICIALIZAR WI-FI
// =============================================================

void setup_wifi() {

  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);

  Serial.println("[WIFI] Conectando...");
  WiFi.begin(ssid, password);
}

// =============================================================
// 15. GERENCIAR WI-FI
// =============================================================

void gerenciarWiFi() {

  if (WiFi.status() == WL_CONNECTED) return;

  if (millis() - ultimaTentativaWiFi <
      INTERVALO_WIFI) {
    return;
  }

  if (!uartLivre()) return;

  ultimaTentativaWiFi = millis();

  Serial.println("[WIFI] Tentando reconectar...");
  WiFi.reconnect();
}

// =============================================================
// 16. RECONEXAO MQTT
// =============================================================

void reconnect() {

  if (WiFi.status() != WL_CONNECTED) return;
  if (client.connected()) return;

  if (!primeiraTentativaMQTT &&
      millis() - ultimaTentativaMQTT <
      INTERVALO_MQTT) {
    return;
  }

  if (!uartLivre()) return;

  primeiraTentativaMQTT = false;
  ultimaTentativaMQTT = millis();

  String clientId = "SmartBird-Gateway-";
  clientId += String(ESP.getChipId(), HEX);

  Serial.print("[MQTT] Conectando ao EMQX... ");

  if (client.connect(
        clientId.c_str(),
        mqtt_user,
        mqtt_pass)) {

    // A sessao limpa nao traz comandos anteriores a esta conexao.
    ultimaConsultaMQTTVazia = millis();
    Serial.println("Conectado!");

    if (client.subscribe(topico_comandos, 1)) {
      Serial.println("[MQTT] Monitorando comandos");
    } else {
      Serial.println("[MQTT] Falha na assinatura!");
    }

  } else {

    Serial.print("[MQTT] Falha. Codigo: ");
    Serial.println(client.state());
  }
}

// =============================================================
// 17. MOSTRAR AVISOS EVENTUAIS
// =============================================================

void mostrarAvisos() {

  if (!uartLivre()) return;
  if (avisoUART == nullptr) return;

  Serial.println(avisoUART);
  avisoUART = nullptr;
}

// =============================================================
// 18. SETUP
// =============================================================

void setup() {

  ultimaSolicitacaoTelemetria = millis();
  Serial.begin(115200);
  Serial.println();

  // UART: mesmos buffers da versao funcional
  portaMega.begin(
    UART_BAUD,
    SWSERIAL_8N1,
    14,
    12,
    false,
    1024, // Buffer RX
    1024  // Buffer de interrupcoes
  );

  if (!portaMega) {
    Serial.println("[ERRO] Falha na SoftwareSerial!");
  }

  // TLS usado no prototipo
  espClient.setInsecure();

  client.setServer(mqtt_server, mqtt_port);
  client.setCallback(callback);

  client.setKeepAlive(60);
  client.setSocketTimeout(5);

  if (!client.setBufferSize(1536)) {
    Serial.println("[ERRO] Buffer MQTT indisponivel!");
  }

  setup_wifi();

  Serial.println();
  Serial.println("================================");
  Serial.println(" SMARTBIRD ESP8266 - V2.4");
  Serial.println(" Ponte MQTT/UART com fila JSON");
  Serial.println("================================");
}

// =============================================================
// 19. LOOP PRINCIPAL
// =============================================================

void loop() {
  lerDadosDoMega();
  atualizarTimeoutTransacaoUART();
  // Mantem a SoftwareSerial em recepcao durante toda a resposta periodica.
  if (transacaoUART == TransacaoUART::AGUARDANDO_TELEMETRIA || !uartLivre()) {
    yield();
    return;
  }

  mostrarJSONRecebido();
  publicarFila();
  mostrarAvisos();
  lerDadosDoMega();

  // Informa a queda antes da reconexao, que pode bloquear por segundos.
  enviarEstadoConectividade();

  gerenciarWiFi();
  reconnect();
  if (tamanhoComandoPendente == 0 && uartLivre() && client.connected()) {
    consultarMQTT();
  }
  lerDadosDoMega();

  // client.loop() pode enviar um PUBACK por TLS depois do callback.
  // Inicia a troca UART so depois da rede e le a resposta no proximo loop.
  enviarComandoPendente();
  solicitarTelemetriaPeriodica();
  yield();
}

// =============================================================
// FIM - SMARTBIRD ESP8266 V2.4
// =============================================================

