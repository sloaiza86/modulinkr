// ModuLinkr, constantes del protocolo LoRa schema v4.0
//
// Fuente normativa: shared/protocol/frame-format.md. Este archivo solo
// materializa en C++ los valores de la spec; cualquier cambio se hace
// primero en el documento y después aquí.
//
// v2.1 (10-jul-2026): TELEMETRY lleva ts de captura (uint32 LE al inicio
// del payload), BEACON lleva epoch del gateway, y aparecen NODE_REGISTER
// (0x04) y WELCOME (0x05) del proceso de registro (spec §13).
//
// v2.2 (11-jul-2026): seguridad de la interfaz aire (spec §14): AES-CCM
// con clave de red, sobre de +8 B por trama (sec_ts + MIC) cuando
// security.enabled == true en el config. Con OFF la trama es idéntica a
// v2.1 salvo el byte de versión.

#pragma once

#include <Arduino.h>

namespace protocol {

constexpr uint8_t kFrameFwNetworkControl = 0x32;
constexpr uint8_t kFrameFwNetworkData = 0x33;
constexpr uint8_t kFrameFwNetworkResult = 0x34;

// Versión del schema (major en el nibble alto, minor en el bajo).
constexpr uint8_t kSchemaVersion = 0x40;  // v4.0, identidad física
constexpr uint8_t kSchemaMajorMask = 0xF0;

// Direcciones especiales (frame-format.md §1.5).
constexpr uint8_t kAddrBroadcast = 0x00;
constexpr uint8_t kAddrGateway   = 0xFF;

// Márgenes de procesamiento entre el fin de una emisión y la respuesta.
constexpr uint32_t kRegisterForwardMarginMs = 1500;
constexpr uint32_t kGatewayReplyMarginMs = 500;

// Tipos de trama (frame-format.md §1.6).
constexpr uint8_t kFrameCatalogRoute = 0x30;
constexpr uint8_t kFrameCatalogRouteAck = 0x31;
constexpr uint8_t kFrameModbusRaw = 0x35;
constexpr uint8_t kFrameModbusRawResult = 0x36;
constexpr uint8_t kFrameModbusRawQuery = 0x37;
constexpr uint8_t kFrameModbusRawReady = 0x38;
constexpr uint32_t kRawListenMs = 2000;
constexpr uint8_t kFrameConfigRoute = 0x2E;
constexpr uint8_t kFrameConfigRouteResult = 0x2F;
constexpr uint8_t kFrameModbusWrite = 0x2C;
constexpr uint8_t kFrameModbusWriteResult = 0x2D;
constexpr uint8_t kFrameFwReport = 0x2A;
constexpr uint8_t kFrameFwReportAck = 0x2B;
constexpr uint8_t kFrameNodeMaintenance = 0x28;
constexpr uint8_t kFrameNodeMaintenanceResult = 0x29;
constexpr uint8_t kFrameTelemetryRoute = 0x25;
constexpr uint8_t kFrameSnRouteRequest = 0x26;
constexpr uint8_t kFrameSnRouteOffer = 0x27;
constexpr uint8_t kFrameTelemetry    = 0x00;
constexpr uint8_t kFrameAck          = 0x01;
constexpr uint8_t kFrameHeartbeat    = 0x02;
constexpr uint8_t kFrameAlarm        = 0x03;
constexpr uint8_t kFrameNodeRegister = 0x04;  // registro del nodo (v2.1, §13)
constexpr uint8_t kFrameWelcome      = 0x05;  // respuesta al registro (v2.1, §13)
constexpr uint8_t kFrameModbusDebug  = 0x06;  // transacción Modbus fallida (v3.2, §15)
constexpr uint8_t kFrameNodeHealth   = 0x07;  // salud de la radio del nodo (v3.3, §16)
// Canal de configuración remota (v3.5, §17). El rango 0x13-0x1F lo reserva
// §11 para comandos por LoRa desde el diseño inicial.
constexpr uint8_t kFrameConfigPush   = 0x13;  // downlink: un fragmento del JSON
constexpr uint8_t kFrameConfigAck    = 0x14;  // uplink: mapa de lo recibido
constexpr uint8_t kFrameConfigCommit = 0x15;  // downlink: aplicar lo reensamblado
constexpr uint8_t kFrameConfigResult = 0x16;  // uplink: veredicto
constexpr uint8_t kFrameConfigGet    = 0x17;  // downlink: pide el config
constexpr uint8_t kFrameConfigData   = 0x18;  // uplink: un fragmento del config
// Actualización de firmware por LoRa (v3.7, §18).
constexpr uint8_t kFrameFwStatus     = 0x1B;  // uplink: por dónde va y en qué estado
constexpr uint8_t kFrameFwInstall    = 0x1C;  // downlink: orden de instalar
constexpr uint8_t kFrameFwResult     = 0x1D;  // uplink: veredicto tras arrancar
// Ventana de silencio (v3.8, §19): el gateway reserva el aire y los nodos
// retienen su cola durante ese rato.
constexpr uint8_t kFrameQuiet        = 0x1E;  // downlink broadcast
// Difusión de firmware (v4.0, §20). Camino paralelo al de §18: la imagen se
// emite una vez para toda la red en vez de una vez por nodo.
constexpr uint8_t kFrameFwBcastOffer = 0x1F;  // difusión: anuncio
constexpr uint8_t kFrameFwBcastData  = 0x20;  // difusión: original o mezcla
constexpr uint8_t kFrameFwBcastPoll  = 0x21;  // downlink: dime qué te falta
constexpr uint8_t kFrameFwBcastMap   = 0x22;  // uplink: mapa de recibidos

// Sondeo de disponibilidad (v4.1, §22). Se pregunta ANTES de comprometer una
// operación, en vez de deducirlo de cuándo se le oyó por última vez: un nodo
// oído hace veinte segundos puede estar ya muerto, y uno oído hace tres
// minutos puede estar perfectamente. Y no pregunta solo si está vivo, sino si
// puede con LO QUE SE LE VA A PEDIR, que no es lo mismo.
constexpr uint8_t kFrameNodePing     = 0x23;  // downlink: ¿puedes con esto?
constexpr uint8_t kFrameNodePong     = 0x24;  // uplink: sí, o no y por qué

// Para qué se pregunta (payload del PING).
constexpr uint8_t kProbeConfigWrite  = 0x01;
constexpr uint8_t kProbeConfigRead   = 0x02;
constexpr uint8_t kProbeFirmware     = 0x03;

// Veredicto del nodo (payload del PONG).
constexpr uint8_t kProbeReady        = 0x00;
constexpr uint8_t kProbeBusy         = 0x01;

// Y por qué no puede, cuando no puede.
constexpr uint8_t kBusyNone          = 0x00;
constexpr uint8_t kBusyFirmware      = 0x01;  // bajando una imagen
constexpr uint8_t kBusyConfigPending = 0x02;  // con un config a medias
constexpr uint8_t kBusyNoClock       = 0x03;  // sin hora sincronizada
constexpr uint8_t kBusyTrial         = 0x04;  // imagen o config a prueba

constexpr uint8_t kFrameBeacon       = 0x10;
constexpr uint8_t kFrameSnRequest    = 0x11;
constexpr uint8_t kFrameSnOffer      = 0x12;

// Status de ACK (frame-format.md §4.2).
constexpr uint8_t kAckOk             = 0x00;
constexpr uint8_t kAckCrcError       = 0x01;
constexpr uint8_t kAckSchemaMismatch = 0x02;
constexpr uint8_t kAckUnknownNode    = 0x03;
constexpr uint8_t kAckDecodeError    = 0x04;
constexpr uint8_t kAckOkViaNbiot     = 0x05;

// Geometría de la trama (frame-format.md §1.4).
// Cabecera de 48 bytes + payload variable + CRC16.
constexpr size_t kHeaderBytes = 48;
constexpr size_t kCrcBytes    = 2;
constexpr size_t kOverhead    = kHeaderBytes + kCrcBytes;  // 50 bytes

// Offsets de los campos de cabecera.
constexpr size_t kOffSchema     = 0;
constexpr size_t kOffNetworkId  = 1;
constexpr size_t kOffHopSrc     = 2;
constexpr size_t kOffHopDst     = 3;
constexpr size_t kOffOriginId   = 4;
constexpr size_t kOffDestId     = 5;
constexpr size_t kOffSeqLow     = 6;
constexpr size_t kOffSeqHigh    = 7;
constexpr size_t kOffFrameType  = 8;
constexpr size_t kOffTtl        = 9;
constexpr size_t kOffPayloadLen = 10;
constexpr size_t kOffOriginUid = 11;
constexpr size_t kOffDestUid = 17;
constexpr size_t kOffCatalog = 23;
constexpr size_t kOffOriginBoot = 31;
constexpr size_t kOffTxUid = 35;
constexpr size_t kOffTxBoot = 41;
constexpr size_t kOffTxCounter = 45;
constexpr size_t kOffPayload    = 48;

// Límite práctico de payload para SF7 BW125 (PHY ~242 B menos overhead).
constexpr size_t kMaxPayload = 192;

// ----- Seguridad de la interfaz aire (v2.2, frame-format.md §14) -----
//
// Trama con security ON: cabecera (48 B, claro) + sec_ts (4 B LE, claro)
// + ciphertext (N B) + MIC (4 B) + CRC16. El CRC sigue cubriendo todos
// los bytes anteriores y se recalcula por salto; el MIC es la validación
// criptográfica (AES-CCM, clave de red de 128 bits).
constexpr size_t kSecTsBytes  = 4;
constexpr size_t kMicBytes    = 4;
constexpr size_t kSecEnvelope = kSecTsBytes + kMicBytes;    // +8 B por trama
constexpr size_t kSecOverhead = kOverhead + kSecEnvelope;   // 58 B fijos
constexpr size_t kOffSecTs      = 48;  // sec_ts, solo con security ON
constexpr size_t kOffSecPayload = 52;  // ciphertext, solo con security ON

constexpr size_t kKeyBytes   = 16;     // AES-128
constexpr size_t kNonceBytes = 13;     // CCM con L = 2 (spec §14.3)

// Payload máximo con security ON: 242 (PHY SF7) - 58 de overhead fijo.
constexpr size_t kMaxPayloadSecure = 184;

// sec_ts por debajo de este valor = salt de emisor sin hora (spec §14.4):
// exento del control de frescura. 0x40000000 ~ año 2004, muy por debajo
// de cualquier epoch real del sistema.
constexpr uint32_t kSecSaltMax = 0x40000000UL;

// Ventana de frescura para tramas de control (ACK, WELCOME, BEACON,
// SN_OFFER), spec §14.5. Constante de firmware, no de config.
constexpr uint32_t kSecFreshnessWindowS = 300;

// Salida del encierro por reloj desfasado (spec §14.5, 1-ago-2026).
//
// La ventana de arriba se aplica también al BEACON, y ahí se muerde la cola:
// si el reloj del nodo se va lejos del de la red, el beacon es lo único que
// puede corregirlo y es justo lo que la ventana descarta. Pasó en banco con un
// gateway sin RTC que repartió su hora de arranque y veinte segundos después
// saltó doce horas al sincronizar por NTP: el nodo quedó sordo a todo hasta
// que se reinició a mano.
//
// La salida: tras este número de BEACON seguidos descartados por rancios y sin
// ninguna recepción válida por medio, el siguiente se admite y su epoch pone
// el reloj en hora. Tres beacons son unos 90 s con el periodo de 30 s.
//
// Lo que se cede: quien grabe un beacon viejo y consiga tapar al gateway ese
// tiempo puede arrastrar el reloj del nodo a la hora de la grabación. Se acepta
// porque el beacon sigue exigiendo MIC válido, así que hace falta la clave de
// la red para siquiera intentarlo, y porque el nodo encerrado no es un riesgo
// hipotético sino algo que ya ocurrió.
constexpr uint8_t kStaleBeaconResync = 3;

// Comparación modular de seq (frame-format.md §5.4):
// a es anterior a b si la distancia hacia delante es menor que medio rango.
inline bool seqOlder(uint16_t a, uint16_t b) {
    return static_cast<uint16_t>(b - a) < 0x8000;
}

}  // namespace protocol
