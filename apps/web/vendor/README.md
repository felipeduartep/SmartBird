# Eclipse Paho MQTT para JavaScript

O SmartBird serve uma cópia do código-fonte de [Paho MQTT 1.0.1 publicado pelo cdnjs](https://cdnjs.cloudflare.com/ajax/libs/paho-mqtt/1.0.1/mqttws31.js). O SHA-256 do arquivo original é `e8195c2b1a3fc8c72f84e71bc9c76c25aaf745466b2fa29878e2e7cf32d705bb`. Consulte as licenças [EPL 1.0](EPL-1.0.txt) e [EDL 1.0](EDL-1.0.txt).

O SmartBird mantém comandos MQTT em trânsito na memória do cliente. Isso preserva o QoS 1 durante a sessão MQTT e permite conectar com o armazenamento do navegador bloqueado. A chamada de desconexão também encerra a conexão WSS pendente, cancela os temporizadores e descarta as opções de autenticação da tentativa.
