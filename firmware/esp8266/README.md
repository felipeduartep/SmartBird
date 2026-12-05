# Ponte ESP8266

Abra `esp8266.ino` no Arduino IDE. A arquitetura identifica o hardware como NodeMCU V3. A compilação da migração usou Arduino CLI 0.35.3, placa `esp8266:esp8266:nodemcuv2`, core ESP8266 3.1.2, PubSubClient 2.8 e ArduinoJson 7.4.3. O sketch também usa ESP8266WiFi, WiFiClientSecure e SoftwareSerial. Na raiz do repositório, reproduza a compilação com `arduino-cli compile --fqbn esp8266:esp8266:nodemcuv2 firmware/esp8266`.

Configure os parâmetros de Wi-Fi e MQTT apenas na cópia local usada para a gravação. Mantenha as credenciais fora do Git. A UART com o Mega opera a **9600 baud**. Confira o terra comum, os níveis lógicos e os pinos antes de conectar as placas. Em bancada, acompanhe a conexão e teste uma consulta de agenda pelo painel até receber o ACK e a resposta.

Para montar o enlace e investigar uma consulta, consulte a [pinagem](../../docs/pinagem.md), o [protocolo](../../docs/protocolo-comunicacao.md) e o [guia da ponte](../../docs/esp8266.md). No primeiro ensaio, confira a assinatura do tópico de comandos e os três pacotes de uma consulta identificada. O [manual de montagem](../../docs/manual-montagem.md) reúne os testes integrados.
