# Firmware do Arduino Mega 2560

O [sketch principal](arduino-mega.ino) deve permanecer na pasta `arduino-mega` com os cabeçalhos e módulos `.cpp`. Para entender o ciclo de controle e localizar cada módulo, consulte o [guia do firmware](../../docs/arduino-mega.md).

## Compilar e gravar

1. Instale o core Arduino AVR Boards e selecione **Arduino Mega or Mega 2560**. Instale ArduinoJson 7.x, HX711 compatível com bogde, Servo, RTClib com Adafruit BusIO e LiquidCrystal_I2C compatível com o LCD 16×2. O core fornece Wire e EEPROM.
2. Na migração foram identificados CLI 0.35.3, AVR 1.8.8, ArduinoJson 7.4.3, HX711 0.6.6, RTClib 2.1.4, Adafruit BusIO 1.17.4 e LiquidCrystal_I2C 2.0.0. A equipe confirmou a compilação posterior do firmware. O resultado de bancada depende das peças e da configuração gravada.
3. Abra o sketch na IDE ou compile a partir da raiz do repositório:

```sh
arduino-cli compile --fqbn arduino:avr:mega firmware/arduino-mega
```

4. Identifique a porta USB do Mega e faça o upload com os atuadores em condição segura. O [manual de montagem](../../docs/manual-montagem.md) detalha a gravação e a ordem dos ensaios.

## Comunicação e primeiro ensaio

- `SMARTBIRD_COMUNICACAO_USB 0` em [Comunicacao.h](Comunicacao.h) seleciona Serial1 a 9600 baud para a ponte e deixa a USB a 115200 para logs.
- O modo de bancada `SMARTBIRD_COMUNICACAO_USB 1` usa a USB a 115200 para JSON. Cada mensagem termina em LF. Nesse modo a mesma porta precisa ficar livre de logs de depuração.
- Confira a [pinagem](../../docs/pinagem.md) antes de ligar TX1/D18 ao RX do ESP com adaptação de nível. Confira retorno comum e compatibilidade elétrica também no sentido inverso.
- Teste o RTC, os reservatórios, o HX711 com pote vazio na tara, a boia e os botões. Verifique o relé sem a bomba e o curso da comporta sem carga. O firmware comanda 45° para fechar e 0° para abrir.
- No modo de integração, consulte `get_system_info` antes de comandar qualquer atuador. Para interpretar o resultado, use o [contrato de comunicação](../../docs/protocolo-comunicacao.md).
