#define MODULINKR_FIRMWARE_VERSION "1.0.0"
#include "../../../shared/diagnostic_log.h"
#include "../../../shared/firmware_identity.h"
#include "../../../shared/serial_startup_delay.h"

// Puente LoRa del Gateway. El enlace USB se describe en el apartado 11 de
// shared/protocol/frame-format.md. Al arrancar se espera la orden RADIO.
// Solo se transmite con el perfil confirmado y la recepción activa.
//
// Se filtra por red y se entregan los bytes al Pi sin interpretar la trama.
// El Pi valida la trama y confirma la telemetría tras guardarla en la cola.
// Así se evita confirmar datos que se perderían si el Pi estuviera apagado.
// Las órdenes TX contienen la trama completa preparada por el Pi.

#include <Arduino.h>
#include <RadioLib.h>
#include <SSD1306Wire.h>
#include "oled_fonts.h"
#include <nvs.h>
#include <array>
#include <stdio.h>
#include <string.h>

#include "protocol.h"
#include "oled_brand.h"
#include "oled_locale.h"
#include "oled_text.h"
#include "oled_setup.h"
#include "wifi_controls.h"

// ----- Pines del módulo de radio LoRa V3 -----
constexpr int8_t kPinNSS     = 8;
constexpr int8_t kPinDIO1    = 14;
constexpr int8_t kPinBUSY    = 13;
constexpr int8_t kPinRESET   = 12;
constexpr int8_t kPinSpiSCK  = 9;
constexpr int8_t kPinSpiMISO = 11;
constexpr int8_t kPinSpiMOSI = 10;
constexpr int8_t kPinPrg     = 0;
constexpr int8_t kPinVEXT    = 36;  // controla alimentación SX1262 + OLED, active LOW

// ----- Pines de la OLED SSD1306 del módulo de radio LoRa V3 (I2C dedicado, ajenos al SPI
// de la radio). RST se pulsa en el arranque; la alimenta VEXT. -----
constexpr int8_t  kPinOledSDA = 17;
constexpr int8_t  kPinOledSCL = 18;
constexpr int8_t  kPinOledRST = 21;
constexpr uint8_t kOledAddr   = 0x3C;

// ----- Parámetros LoRa fijos (no varían por red) -----
constexpr uint8_t  kCodingRate    = LORA_CR_DENOM;
constexpr uint8_t  kSyncWord      = LORA_SYNC_WORD;
constexpr uint8_t  kPreambleLen   = 8;

// La Raspberry Pi envía el perfil completo por USB después de cada arranque.
struct RadioProfile {
    uint32_t network_id;
    uint32_t freq_hz;
    uint32_t sf;
    uint32_t bw_khz;
    uint32_t tx_dbm;
    char band[3];

    bool fitsBand(const char* name) const {
        if (bw_khz != 125 && bw_khz != 250 && bw_khz != 500) return false;
        const uint32_t half_hz = bw_khz * 500UL;
        if (strcmp(name, "LF") == 0) return freq_hz >= 470000000UL + half_hz && freq_hz <= 510000000UL - half_hz;
        if (strcmp(name, "HF") == 0) return freq_hz >= 863000000UL + half_hz && freq_hz <= 928000000UL - half_hz;
        return false;
    }

    bool matches(const RadioProfile& other) const {
        return network_id == other.network_id && freq_hz == other.freq_hz &&
               sf == other.sf && bw_khz == other.bw_khz && tx_dbm == other.tx_dbm &&
               strcmp(band, other.band) == 0;
    }
};

RadioProfile g_profile{};
constexpr int16_t kInvalidCommand = -30001;
constexpr int16_t kRadioUnavailable = -30002;
constexpr int16_t kStartupStorageUnavailable = -30003;
constexpr char kStartupNamespace[] = "serialboot";
constexpr char kStartupDelayKey[] = "delay_s";
constexpr uint8_t kRxRetryLimit = 3;
constexpr uint32_t kRxRetryIntervalMs = 250;
bool g_profile_valid = false;
bool g_profile_confirmed = false;
int16_t g_rx_status = kRadioUnavailable;
uint8_t g_rx_retries = 0;
uint32_t g_last_rx_attempt_ms = 0;

// SPI del módulo de radio LoRa V3 (no son los pines default del ESP32-S3).
SPIClass loraSpi(HSPI);
SX1262   radio = new Module(kPinNSS, kPinDIO1, kPinRESET, kPinBUSY, loraSpi);

// OLED del panel: 128x64 por I2C. El Pi le empuja el estado por serie
// (línea "OLED ...", ver frame-format.md §12) y el módulo de radio LoRa solo lo dibuja.
SSD1306Wire display(kOledAddr, kPinOledSDA, kPinOledSCL);

enum class OledState { starting, operating, hotspot, wifi_connecting, restarting, disconnected, radio_unavailable, setup, installing };
constexpr uint32_t kOledStatusTimeoutMs = 20000;
constexpr uint32_t kOledRestartTimeoutMs = 90000;
OledState g_oled_state = OledState::starting;
OledState g_oled_view = OledState::starting;
bool g_oled_radio_unavailable = false;
const oled_locale::Messages* g_oled_locale = &oled_locale::kDefault;
const oled_locale::Messages* g_saved_oled_locale = &oled_locale::kDefault;
constexpr uint32_t kOledLocaleSaveRetryMs = 60000;
uint32_t g_oled_locale_save_at = 0;
uint32_t g_oled_status_at = 0;
char g_oled_address[oled_setup::kAddressCapacity] = "";
oled_setup::NodeCount g_oled_node_count;
char g_oled_setup_code[9] = "";
uint32_t g_oled_setup_duration_ms = 0;
char g_hotspot_ssid[10] = "";
char g_hotspot_address[oled_setup::kAddressCapacity] = "";
char g_hotspot_password[16] = "";
wifi_controls::PrgButton g_prg;

volatile bool g_rx_flag = false;
uint32_t      g_rx_count = 0;   // tramas volcadas al Pi
uint32_t      g_rx_err   = 0;   // errores de recepción (CRC PHY, etc.)
uint32_t      g_rx_alien = 0;   // tramas descartadas por network_id ajeno
uint32_t      g_tx_count = 0;   // tramas transmitidas por orden del Pi

// Búfer de una línea de entrada del Pi.
constexpr size_t kInLineMax = 1024;  // holgado: trama máx ~242 B = ~484 hex
char   g_in_line[kInLineMax];
size_t g_in_len = 0;
bool   g_discard_input_line = false;

IRAM_ATTR void onDio1() {
    // DIO1 dispara tanto "RX done" como "TX done". En este firmware solo
    // interesa el RX done; el TX se hace con radio.transmit() bloqueante y
    // se limpia el flag tras él.
    g_rx_flag = true;
}

void printBanner() {
    // La identidad de arranque sigue disponible para gateways anteriores.
    Serial.printf("  ModuLinkr/gateway-radio  v%s\n", firmwareIdentity());
    diag::log("INFO", "radio.init", "init.firmware", "version=%s hardware=LoRa_V3_SX1262", firmwareIdentity());
    diag::log("INFO", "radio.init", "init.awaiting_profile", "chip=SX1262");
}

// Vuelca la trama cruda al Pi con el formato que espera el servicio del Pi.
void dumpFrame(const uint8_t* buf, size_t len, float rssi, float snr) {
    Serial.printf("[rx] #%lu len=%u rssi=%.1f snr=%.1f hex=",
                  static_cast<unsigned long>(g_rx_count),
                  static_cast<unsigned>(len),
                  rssi, snr);
    for (size_t i = 0; i < len; ++i) {
        Serial.printf("%02X", buf[i]);
    }
    Serial.println();
}

void pollRadioRx();

// Se limpia DIO1 antes del rearme, para descartar el fin del TX sin borrar
// la interrupción de un paquete que llegue justo al volver a escuchar.
int16_t startRadioRx(bool announce_transition = false) {
    const int16_t previous = g_rx_status;
    g_rx_flag = false;
    g_rx_status = radio.startReceive();
    g_last_rx_attempt_ms = millis();
    if (g_rx_status == RADIOLIB_ERR_NONE) g_oled_radio_unavailable = false;
    else if (g_rx_retries == 0) g_oled_radio_unavailable = true;
    if (announce_transition && g_rx_status != previous) {
        Serial.printf("[radio-rx] status=%d\n", g_rx_status);
    }
    return g_rx_status;
}

void reportTx(const char* id, size_t len, int16_t status) {
    Serial.printf("[tx] id=%s len=%u tx=%d rx=%d total=%lu\n", id,
                  static_cast<unsigned>(len), status, g_rx_status,
                  static_cast<unsigned long>(g_tx_count));
}

void txRaw(const char* id, uint8_t* frame, size_t len) {
    pollRadioRx();
    if (!g_profile_confirmed || g_rx_status != RADIOLIB_ERR_NONE) {
        reportTx(id, len, kRadioUnavailable);
        return;
    }
    const int16_t status = radio.transmit(frame, len);
    if (status == RADIOLIB_ERR_NONE) ++g_tx_count;
    g_rx_retries = kRxRetryLimit;
    startRadioRx();
    reportTx(id, len, status);
}

// Decodifica un hexstring ASCII a bytes. Devuelve el número de bytes
// escritos, o 0 si el hex es inválido (longitud impar o carácter no hex).
size_t hexToBytes(const char* hex, size_t hex_len, uint8_t* out, size_t out_max) {
    if (hex_len == 0 || (hex_len & 1)) return 0;
    const size_t n = hex_len / 2;
    if (n > out_max) return 0;
    auto nib = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        return -1;
    };
    for (size_t i = 0; i < n; ++i) {
        const int hi = nib(hex[2 * i]);
        const int lo = nib(hex[2 * i + 1]);
        if (hi < 0 || lo < 0) return 0;
        out[i] = static_cast<uint8_t>((hi << 4) | lo);
    }
    return n;
}

// Arranca la OLED: pulso de RST (la alimenta VEXT, ya activo) e init del
// controlador. Orientación volteada, la del montaje del módulo de radio LoRa V3.
void initDisplay() {
    pinMode(kPinOledRST, OUTPUT);
    digitalWrite(kPinOledRST, LOW);
    delay(20);
    digitalWrite(kPinOledRST, HIGH);
    delay(20);
    display.init();
    display.flipScreenVertically();
    display.setTextAlignment(TEXT_ALIGN_LEFT);
    display.setFont(Fixed_6x10);
}

OledState oledView() {
    // Se conserva la vista de recuperación o de pérdida de enlace con el Pi
    // mientras tiene una indicación propia para el usuario.
    if (g_oled_radio_unavailable &&
        (g_oled_state == OledState::starting || g_oled_state == OledState::operating)) {
        return OledState::radio_unavailable;
    }
    return g_oled_state;
}

enum class OledAlign { left, center, right };
constexpr int kLeftTextEdge = 3;
constexpr int kRightTextEdge = 125;
constexpr int kFullTextWidth = 123;

void drawOledText(const char* value, int top, const uint8_t* font = Fixed_6x10,
                  OledAlign alignment = OledAlign::right) {
    const auto ink = oled_text::measure(font, value, std::strlen(value));
    int left = kRightTextEdge - ink.width;
    if (alignment == OledAlign::center) left = (128 - ink.width) / 2;
    if (alignment == OledAlign::left) left = kLeftTextEdge;
    display.setFont(font);
    display.setTextAlignment(TEXT_ALIGN_LEFT);
    display.drawString(left - ink.left, top - ink.top, value);
}

void drawOledWrappedText(const char* value, int top, int next_top, int width,
                         OledAlign alignment = OledAlign::right) {
    // El catálogo puede indicar dónde separar una frase. En los demás casos se equilibra la anchura.
    const char* split = std::strchr(value, '\n');
    if (!split && oled_text::measure(Fixed_6x10, value, std::strlen(value)).width <= width) {
        drawOledText(value, top, Fixed_6x10, alignment);
        return;
    }
    int best = width + 1;
    const char* space = split ? nullptr : std::strchr(value, ' ');
    for (; space; space = std::strchr(space + 1, ' ')) {
        const int left = oled_text::measure(Fixed_6x10, value, space - value).width;
        const int right = oled_text::measure(Fixed_6x10, space + 1, std::strlen(space + 1)).width;
        const int difference = left > right ? left - right : right - left;
        if (left <= width && right <= width && difference < best) {
            split = space;
            best = difference;
        }
    }
    if (!split) return;
    char first[kFullTextWidth + 1];
    const auto count = static_cast<size_t>(split - value);
    if (count >= sizeof(first)) return;
    std::memcpy(first, value, count);
    first[count] = '\0';
    drawOledText(first, top, Fixed_6x10, alignment);
    drawOledText(split + 1, next_top, Fixed_6x10, alignment);
}

std::array<char, oled_setup::kAddressCapacity> oledHostFromOrigin(const char* origin) {
    const char* start = origin + sizeof("https://") - 1;
    const bool bracketed = *start == '[';
    if (bracketed) ++start;
    const char* end = std::strchr(start, bracketed ? ']' : ':');
    const size_t length = end ? static_cast<size_t>(end - start) : std::strlen(start);
    std::array<char, oled_setup::kAddressCapacity> host{};
    std::memcpy(host.data(), start, length);
    return host;
}

bool oledHostFits(const char* host) {
    return oled_text::measure(Fixed_6x10, host, std::strlen(host)).width <= kFullTextWidth;
}

void drawOledHost(const char* host, int top) {
    drawOledText(host, top, wifi_controls::validIp(host) ? Arimo_16 : Fixed_6x10);
}

void drawOledWrappedHost(const char* host, int first_top, int second_top, int first_width = kFullTextWidth) {
    const size_t length = std::strlen(host);
    size_t split = 0;
    int best = 2 * kFullTextWidth + 1;
    for (size_t index = 1; index < length; ++index) {
        const int left = oled_text::measure(Fixed_6x10, host, index).width;
        if (left > first_width) break;
        const int right = oled_text::measure(Fixed_6x10, host + index, length - index).width;
        if (right > kFullTextWidth) continue;
        const char separator = host[index - 1];
        const int penalty = separator == '.' || separator == ':' || separator == '-' ? 0 : kFullTextWidth;
        const int difference = left > right ? left - right : right - left;
        if (penalty + difference < best) {
            split = index;
            best = penalty + difference;
        }
    }
    if (!split) return;
    char first[oled_setup::kAddressCapacity];
    std::memcpy(first, host, split);
    first[split] = '\0';
    drawOledText(first, first_top);
    drawOledText(host + split, second_top);
}

void drawOledCompactBrand(int top) {
    using namespace oled_brand;
    display.drawXbm((128 - kT1CompactWidth) / 2, top, kT1CompactWidth, kT1CompactHeight, kT1Compact);
}

void drawOledSymbol(int top) {
    using namespace oled_brand;
    display.drawXbm(4, top, kQ0Width, kQ0Height, kQ0);
}

void drawOledBrandMessage(const char* message) {
    using namespace oled_brand;
    const bool wrapped = std::strchr(message, '\n') ||
                         oled_text::measure(Fixed_6x10, message, std::strlen(message)).width > kFullTextWidth;
    display.drawXbm((128 - kT1LargeWidth) / 2, wrapped ? 9 : 12, kT1LargeWidth, kT1LargeHeight, kT1Large);
    drawOledWrappedText(message, wrapped ? 38 : 45, 50, kFullTextWidth, OledAlign::center);
}

void drawOledAccessFooter(const char* origin) {
    const auto host = oledHostFromOrigin(origin);
    display.drawHorizontalLine(kLeftTextEdge, 41, kRightTextEdge - kLeftTextEdge);
    if (oledHostFits(host.data())) drawOledHost(host.data(), 47);
    else drawOledWrappedHost(host.data(), 44, 55);
}

void drawOledNodeCount(const oled_locale::Messages& text) {
    drawOledText(text.online_nodes.first, 20, Fixed_6x10, OledAlign::left);
    drawOledText(text.online_nodes.second, 30, Fixed_6x10, OledAlign::left);
    char count[16];
    const char* value = text.no_data;
    if (g_oled_node_count.available) {
        snprintf(count, sizeof(count), text.node_count, g_oled_node_count.online, g_oled_node_count.total);
        value = count;
    }
    // Las traducciones largas de «Sin datos» deben respetar la columna de la izquierda.
    const bool wide = oled_text::measure(Arimo_16, value, std::strlen(value)).width > 78;
    drawOledText(value, wide ? 25 : 23, wide ? Fixed_6x10 : Arimo_16);
}

void drawOledNoNetwork(const oled_locale::Messages& text) {
    // Si el estado no cabe junto al isotipo, ocupa una fila completa debajo.
    const bool wide = oled_text::measure(Arimo_16, text.no_network, std::strlen(text.no_network)).width > 98;
    drawOledSymbol(wide ? 2 : 8);
    drawOledText(oled_locale::kGatewayLabel, 5);
    drawOledText(text.no_network, wide ? 24 : 18, Arimo_16);
    drawOledWrappedText(text.check_network, wide ? 42 : 38, wide ? 53 : 50, kFullTextWidth);
}

void drawOledDisconnected(const oled_locale::Messages& text) {
    const char* action = g_oled_address[0] ? text.disconnect_action : nullptr;
    const bool wrapped = action && oled_text::measure(Fixed_6x10, action, std::strlen(action)).width > kFullTextWidth;
    drawOledCompactBrand(wrapped ? 1 : 2);
    drawOledText(oled_locale::kGatewayLabel, wrapped ? 17 : 21, Fixed_6x10, OledAlign::center);
    drawOledText(text.no_response, wrapped ? 27 : 33, Arimo_16, OledAlign::center);
    if (action) drawOledWrappedText(action, wrapped ? 43 : 53, 54, kFullTextWidth, OledAlign::center);
}

void renderOled(OledState view, const oled_locale::Messages& text) {
    switch (view) {
        case OledState::starting:
            drawOledBrandMessage(text.starting);
            break;
        case OledState::hotspot: {
            const auto host = oledHostFromOrigin(g_hotspot_address);
            const bool wrapped = !oledHostFits(host.data());
            // Se reservan dos filas para un dominio largo, incluso si la clave lleva descendentes.
            drawOledSymbol(wrapped ? 9 : 14);
            drawOledText(text.join_setup_network, wrapped ? 0 : 1);
            drawOledText(g_hotspot_ssid, wrapped ? 9 : 11);
            drawOledText(text.password, wrapped ? 17 : 21);
            drawOledText(g_hotspot_password, wrapped ? 26 : 31);
            if (wrapped) drawOledWrappedHost(host.data(), 35, 45);
            else drawOledHost(host.data(), 41);
            drawOledText(text.retry_wifi, 55);
            break;
        }
        case OledState::setup:
            drawOledSymbol(16);
            drawOledText(text.configure_gateway, 2);
            drawOledText(text.setup_code, 14);
            drawOledText(g_oled_setup_code, 26, Arimo_16);
            drawOledAccessFooter(g_oled_address);
            break;
        case OledState::installing:
            drawOledCompactBrand(2);
            drawOledWrappedText(text.continue_setup, 19, 30, 85, OledAlign::center);
            drawOledAccessFooter(g_oled_address);
            break;
        case OledState::operating:
            if (!g_oled_address[0]) {
                drawOledNoNetwork(text);
                break;
            }
            drawOledCompactBrand(2);
            drawOledNodeCount(text);
            drawOledAccessFooter(g_oled_address);
            break;
        case OledState::restarting:
            drawOledBrandMessage(text.gateway_starting);
            break;
        case OledState::wifi_connecting:
            drawOledBrandMessage(text.wifi_connecting);
            break;
        case OledState::radio_unavailable:
            drawOledCompactBrand(7);
            drawOledText(text.radio_unavailable.first, 30, Fixed_6x10, OledAlign::center);
            drawOledText(text.radio_unavailable.second, 41, Arimo_16, OledAlign::center);
            break;
        case OledState::disconnected:
            drawOledDisconnected(text);
            break;
    }
}

void renderStatus() {
    const auto view = oledView();
    const auto& text = *g_oled_locale;
    display.clear();
    display.setTextAlignment(TEXT_ALIGN_LEFT);
    display.setFont(Fixed_6x10);
    renderOled(view, text);
    display.display();
    if (view != g_oled_view) {
        constexpr const char* names[] = {
            "starting", "operating", "hotspot", "wifi_connecting", "restarting", "disconnected", "radio_unavailable",
            "setup", "installing"
        };
        g_oled_view = view;
        diag::log("INFO", "radio.display", "oled.state_changed", "state=%s", names[static_cast<unsigned>(view)]);
    }
}

const oled_locale::Messages* loadOledLocale() {
    nvs_handle_t handle;
    if (nvs_open(oled_locale::kNamespace, NVS_READONLY, &handle) != ESP_OK) {
        return &oled_locale::kDefault;
    }
    char tag[16];
    size_t length = sizeof(tag);
    const esp_err_t result = nvs_get_str(handle, oled_locale::kStorageKey, tag, &length);
    nvs_close(handle);
    const auto* saved = result == ESP_OK ? oled_locale::find(tag) : nullptr;
    return saved ? saved : &oled_locale::kDefault;
}

void handleOledLocale(const char* tag) {
    const auto* requested = oled_locale::find(tag);
    if (!requested) return;
    const bool changed = requested != g_oled_locale;
    if (changed) {
        g_oled_locale = requested;
        renderStatus();
    }
    if (requested == g_saved_oled_locale ||
        (!changed && millis() - g_oled_locale_save_at < kOledLocaleSaveRetryMs)) return;

    g_oled_locale_save_at = millis();
    nvs_handle_t handle;
    if (nvs_open(oled_locale::kNamespace, NVS_READWRITE, &handle) == ESP_OK) {
        const bool saved = nvs_set_str(handle, oled_locale::kStorageKey, requested->tag) == ESP_OK &&
                           nvs_commit(handle) == ESP_OK;
        nvs_close(handle);
        if (saved) {
            g_saved_oled_locale = requested;
            return;
        }
    }
    diag::log("WARNING", "radio.display", "oled.locale_save_failed", "locale=%s", requested->tag);
}

void updateOled(OledState next, bool data_changed = false) {
    if (g_oled_state == OledState::hotspot && next != OledState::hotspot) {
        std::memset(g_hotspot_password, 0, sizeof(g_hotspot_password));
    }
    if (g_oled_state == OledState::setup && next != OledState::setup) {
        std::memset(g_oled_setup_code, 0, sizeof(g_oled_setup_code));
        g_oled_setup_duration_ms = 0;
    }
    if (next != OledState::operating) g_oled_node_count = {};
    g_oled_state = next;
    g_oled_status_at = millis();
    if (data_changed || oledView() != g_oled_view) renderStatus();
}

bool setOledAddress(const char* address) {
    if (std::strcmp(g_oled_address, address) == 0) return false;
    std::strcpy(g_oled_address, address);
    if (*address) {
        diag::log("INFO", "radio.display", "oled.access_address", "address=%s", address);
    }
    return true;
}

void handleOledAccess(char* fields) {
    oled_setup::NodeCount count;
    if (!oled_setup::parseAccess(fields, count)) return;
    const bool count_changed = !g_oled_node_count.matches(count);
    g_oled_node_count = count;
    const bool address_changed = setOledAddress(std::strcmp(fields, "-") == 0 ? "" : fields);
    updateOled(OledState::operating, address_changed || count_changed);
}

void pollOledStatus() {
    if (g_oled_state == OledState::disconnected) return;
    const uint32_t timeout = g_oled_state == OledState::restarting ? kOledRestartTimeoutMs : kOledStatusTimeoutMs;
    const uint32_t elapsed = millis() - g_oled_status_at;
    if (elapsed >= timeout) {
        updateOled(OledState::disconnected);
    } else if (g_oled_state == OledState::setup && elapsed >= g_oled_setup_duration_ms) {
        updateOled(OledState::operating);
    } else if (oledView() != g_oled_view) {
        renderStatus();
    }
}

// El identificador solo se devuelve cuando se puede asociar a una orden completa.
const char* takeRequestId(char*& fields) {
    char* id = fields;
    for (size_t i = 0; i < 16; ++i) {
        const char c = id[i];
        if (!(c >= '0' && c <= '9') && !(c >= 'a' && c <= 'f')) return nullptr;
    }
    if (id[16] == ' ') {
        id[16] = '\0';
        fields = id + 17;
    } else if (id[16] == '\0') {
        fields = id + 16;
    } else {
        return nullptr;
    }
    return id;
}

bool readProfileField(const char*& input, uint32_t& value, char delimiter) {
    if (*input < '0' || *input > '9') return false;
    value = 0;
    while (*input >= '0' && *input <= '9') {
        const uint32_t digit = *input++ - '0';
        if (value > (UINT32_MAX - digit) / 10) return false;
        value = value * 10 + digit;
    }
    if (*input != delimiter) return false;
    if (delimiter) ++input;
    return true;
}

uint8_t storedStartupDelay() {
    nvs_handle_t handle;
    if (nvs_open(kStartupNamespace, NVS_READONLY, &handle) != ESP_OK) {
        return serial_startup::kDefaultSeconds;
    }
    uint8_t seconds = 0;
    const esp_err_t result = nvs_get_u8(handle, kStartupDelayKey, &seconds);
    nvs_close(handle);
    return result == ESP_OK && serial_startup::validSeconds(seconds)
        ? seconds : serial_startup::kDefaultSeconds;
}

bool storeStartupDelay(uint8_t seconds) {
    nvs_handle_t handle;
    if (nvs_open(kStartupNamespace, NVS_READWRITE, &handle) != ESP_OK) return false;
    uint8_t previous = 0;
    const esp_err_t retrieved = nvs_get_u8(handle, kStartupDelayKey, &previous);
    const bool unchanged = (retrieved == ESP_OK && previous == seconds) ||
        (retrieved == ESP_ERR_NVS_NOT_FOUND && seconds == serial_startup::kDefaultSeconds);
    const bool saved = unchanged || (nvs_set_u8(handle, kStartupDelayKey, seconds) == ESP_OK &&
                                      nvs_commit(handle) == ESP_OK);
    nvs_close(handle);
    return saved && storedStartupDelay() == seconds;
}

void handleStartupLine(char* fields) {
    const char* id = takeRequestId(fields);
    if (!id) return;
    const char* input = fields;
    uint32_t seconds = 0;
    int16_t status = kInvalidCommand;
    if (readProfileField(input, seconds, '\0') && seconds <= serial_startup::kMaxSeconds) {
        status = storeStartupDelay(static_cast<uint8_t>(seconds)) ? 0 : kStartupStorageUnavailable;
    }
    Serial.printf("[startup] id=%s status=%d delay_s=%u\n", id, status,
                  static_cast<unsigned>(storedStartupDelay()));
}

int16_t setRadioProfile(const RadioProfile& profile) {
    if (!g_profile_valid) {
        // El SX1262 se mantiene en reset hasta recibir un perfil válido.
        delay(10);
        digitalWrite(kPinRESET, HIGH);
        delay(20);
        const int16_t status = radio.begin(
            profile.freq_hz / 1.0e6f, profile.bw_khz, profile.sf, kCodingRate, kSyncWord,
            profile.tx_dbm, kPreambleLen, 1.8f, true  // TCXO de 1,8 V y regulador LDO.
        );
        if (status == RADIOLIB_ERR_NONE) radio.setDio1Action(onDio1);
        else diag::log("ERROR", "radio.init", "init.failed", "code=%d", status);
        return status;
    }
    int16_t status = radio.standby();
    if (status == RADIOLIB_ERR_NONE) status = radio.setFrequency(profile.freq_hz / 1.0e6f);
    if (status == RADIOLIB_ERR_NONE) status = radio.setSpreadingFactor(profile.sf);
    if (status == RADIOLIB_ERR_NONE) status = radio.setBandwidth(profile.bw_khz);
    if (status == RADIOLIB_ERR_NONE) status = radio.setOutputPower(profile.tx_dbm);
    return status;
}

void reportProfile(const char* id, int16_t status) {
    const RadioProfile profile = g_profile_valid ? g_profile : RadioProfile{};
    Serial.printf("[radio] id=%s net_id=%u freq_hz=%lu sf=%u bw_khz=%u status=%d rx=%d valid=%u tx_dbm=%u band=%s\n",
                  id, static_cast<unsigned>(profile.network_id), static_cast<unsigned long>(profile.freq_hz),
                  static_cast<unsigned>(profile.sf), static_cast<unsigned>(profile.bw_khz),
                  status, g_rx_status, static_cast<unsigned>(g_profile_valid),
                  static_cast<unsigned>(profile.tx_dbm), g_profile_valid ? profile.band : "NONE");
}

void handleRadioLine(char* fields) {
    const char* id = takeRequestId(fields);
    if (!id) return;
    const char* input = fields;
    RadioProfile requested{};
    if (!readProfileField(input, requested.network_id, ' ') ||
        !readProfileField(input, requested.freq_hz, ' ') ||
        !readProfileField(input, requested.sf, ' ') ||
        !readProfileField(input, requested.bw_khz, ' ') ||
        !readProfileField(input, requested.tx_dbm, ' ') ||
        requested.network_id < 1 || requested.network_id > 254 ||
        requested.sf < 7 || requested.sf > 12 ||
        requested.tx_dbm < 2 || requested.tx_dbm > 22 || !requested.fitsBand(input)) {
        g_profile_confirmed = false;
        reportProfile(id, kInvalidCommand);
        return;
    }
    std::memcpy(requested.band, input, sizeof(requested.band));
    if (g_profile_valid && g_profile.matches(requested)) {
        // El Pi consulta periódicamente. Una recepción sana sigue sin interrupción.
        g_profile_confirmed = true;
        if (g_rx_status != RADIOLIB_ERR_NONE) {
            g_rx_retries = kRxRetryLimit;
            startRadioRx();
        }
        reportProfile(id, RADIOLIB_ERR_NONE);
        return;
    }

    pollRadioRx();
    g_profile_confirmed = false;
    const int16_t status = setRadioProfile(requested);
    if (status == RADIOLIB_ERR_NONE) {
        g_profile = requested;
        g_profile_valid = true;
        g_profile_confirmed = true;
    } else if (g_profile_valid) {
        // Un ajuste puede fallar después de modificar el chip. Se recuperan todos.
        const int16_t restored = setRadioProfile(g_profile);
        g_profile_valid = restored == RADIOLIB_ERR_NONE;
        if (!g_profile_valid) {
            diag::log("ERROR", "radio.config", "radio.restore_failed", "code=%d", restored);
        }
    }
    if (g_profile_valid) {
        g_rx_retries = kRxRetryLimit;
        startRadioRx();
    } else {
        digitalWrite(kPinRESET, LOW);
        g_rx_status = kRadioUnavailable;
        g_rx_retries = 0;
        g_oled_radio_unavailable = true;
    }
    reportProfile(id, status);
}

void handleInLine(char* line, size_t len) {
    // Trim de espacios/CR al final.
    while (len > 0 && (line[len - 1] == '\r' || line[len - 1] == ' ')) {
        line[--len] = '\0';
    }
    if (len == 0 || memchr(line, '\0', len) != nullptr) return;
    if (strcmp(line, "FW?") == 0) {
        Serial.printf("[fw] version=%s\n", firmwareIdentity());
        return;
    }


    if (len >= 3 && strncmp(line, "TX ", 3) == 0) {
        char* hex = line + 3;
        const char* id = takeRequestId(hex);
        if (!id) return;
        static uint8_t frame[protocol::kMaxFrameBytes];
        const size_t n = hexToBytes(hex, strlen(hex), frame, sizeof(frame));
        if (n < protocol::kMinFrameBytes) {
            reportTx(id, n, kInvalidCommand);
            return;
        }
        txRaw(id, frame, n);
    } else if (len >= 8 && strncmp(line, "WIFI_AP ", 8) == 0) {
        char ssid[10], address[oled_setup::kAddressCapacity], password[16];
        if (wifi_controls::parseStatus(line + 8, ssid, address, password)) {
            const bool changed = std::strcmp(ssid, g_hotspot_ssid) || std::strcmp(address, g_hotspot_address) ||
                                 std::strcmp(password, g_hotspot_password);
            std::strcpy(g_hotspot_ssid, ssid);
            std::strcpy(g_hotspot_address, address);
            std::strcpy(g_hotspot_password, password);
            updateOled(OledState::hotspot, changed);
            std::memset(password, 0, sizeof(password));
        } else {
            diag::log("WARNING", "radio.wifi", "wifi.invalid_status", "discarded=true");
        }
        std::memset(line + 8, 0, len - 8);
    } else if (len >= 13 && strncmp(line, "OLED_RESTART ", 13) == 0) {
        char* fields = line + 13;
        const char* id = takeRequestId(fields);
        if (id && *fields == '\0') {
            updateOled(OledState::restarting);
            Serial.printf("[oled] id=%s state=restarting\n", id);
        }
    } else if (strcmp(line, "OLED_WIFI_CONNECTING") == 0) {
        updateOled(OledState::wifi_connecting);
    } else if (len >= 11 && strncmp(line, "OLED_SETUP ", 11) == 0) {
        oled_setup::Status status{};
        if (oled_setup::parse(line + 11, status)) {
            const bool address_changed = setOledAddress(status.address);
            const bool changed = address_changed || std::strcmp(g_oled_setup_code, status.code);
            std::strcpy(g_oled_setup_code, status.code);
            g_oled_setup_duration_ms = status.duration_ms;
            updateOled(OledState::setup, changed);
        }
        std::memset(status.code, 0, sizeof(status.code));
        std::memset(line + 11, 0, len - 11);
    } else if (len >= 12 && strncmp(line, "OLED_LOCALE ", 12) == 0) {
        handleOledLocale(line + 12);
    } else if (len > 12 && strncmp(line, "OLED_ACCESS ", 12) == 0) {
        handleOledAccess(line + 12);
    } else if (len > 16 && strncmp(line, "OLED_INSTALLING ", 16) == 0) {
        if (oled_setup::validAddress(line + 16)) {
            updateOled(OledState::installing, setOledAddress(line + 16));
        }
    } else if (len >= 6 && strncmp(line, "RADIO ", 6) == 0) {
        handleRadioLine(line + 6);
    } else if (len >= 8 && strncmp(line, "STARTUP ", 8) == 0) {
        handleStartupLine(line + 8);
    } else {
        diag::log("INFO", "radio.in", "in.unknown_command", "allowed='TX|WIFI_AP|OLED_ACCESS|OLED_WIFI_CONNECTING|OLED_RESTART|OLED_LOCALE|OLED_SETUP|OLED_INSTALLING|RADIO|STARTUP'");
    }
}

// Lee sin bloquear lo que haya en el USB y arma líneas terminadas en '\n'.
void pollInput() {
    while (Serial.available() > 0) {
        const int c = Serial.read();
        if (c < 0) break;
        if (c == '\n') {
            if (!g_discard_input_line) {
                g_in_line[g_in_len] = '\0';
                handleInLine(g_in_line, g_in_len);
            }
            g_in_len = 0;
            g_discard_input_line = false;
            return;  // Se atiende RX entre órdenes, aunque el USB tenga cola.
        }
        if (g_discard_input_line) continue;
        if (g_in_len < kInLineMax - 1) {
            g_in_line[g_in_len++] = static_cast<char>(c);
        } else {
            // El resto de una línea desbordada no debe interpretarse como otra orden.
            g_discard_input_line = true;
            diag::log("WARNING", "radio.in", "in.line_dropped", "reason=too_long");
        }
    }
}

// Se comprueba la longitud antes de leer el identificador de red.
void processFrame(const uint8_t* buf, size_t len, float rssi, float snr) {
    using namespace protocol;

    if (!g_profile_valid || len < kMinFrameBytes || len > kMaxFrameBytes) {
        return;
    }
    if (buf[kOffNetworkId] != g_profile.network_id) {
        g_rx_alien++;
        return;  // tráfico de otra red: descartar en silencio
    }

    g_rx_count++;
    dumpFrame(buf, len, rssi, snr);
}

void setup() {
    pinMode(kPinRESET, OUTPUT);
    digitalWrite(kPinRESET, LOW);
    g_profile = {};
    g_profile_valid = false;
    g_profile_confirmed = false;
    g_rx_status = kRadioUnavailable;
    g_rx_retries = 0;
    g_rx_flag = false;
    pinMode(kPinPrg, INPUT_PULLUP);
    // Búfer de recepción amplio ANTES de abrir el puerto.
    //
    // radio.transmit() es bloqueante: durante los 185 ms que dura un fragmento
    // este bucle no lee nada de lo que el Pi le manda, y con el búfer por
    // defecto lo que llegue en ese rato se pierde. El 1-ago-2026 el nodo se
    // perdió la mitad de los beacons durante una subida de firmware y llegó a
    // quedarse sin padre cuatro veces: el Pi los emitía puntualmente y aquí no
    // llegaban. Una línea de fragmento son unos 470 caracteres, así que el
    // búfer tiene que tener holgura para varias.
    Serial.setRxBufferSize(4096);
    Serial.begin(115200);

    // La pantalla se enciende antes de la pausa de los logs.
    pinMode(kPinVEXT, OUTPUT);
    digitalWrite(kPinVEXT, LOW);
    delay(100);
    initDisplay();
    g_oled_node_count = {};
    g_oled_state = OledState::starting;
    g_oled_view = OledState::starting;
    g_oled_radio_unavailable = false;
    g_oled_locale = g_saved_oled_locale = loadOledLocale();
    std::memset(g_hotspot_password, 0, sizeof(g_hotspot_password));
    renderStatus();

    // Espera a que el host abra el CDC, máximo 3 s.
    while (!Serial && millis() < 3000) {
        delay(10);
    }
    delay(200);
    const uint8_t startup_seconds = storedStartupDelay();
    if (startup_seconds) delay(static_cast<uint32_t>(startup_seconds) * 1000);

    g_oled_status_at = millis();
    printBanner();

    loraSpi.begin(kPinSpiSCK, kPinSpiMISO, kPinSpiMOSI, kPinNSS);
}

void pollRadioRx() {
    if (!g_profile_valid) return;
    if (g_rx_status != RADIOLIB_ERR_NONE) {
        if (g_rx_retries && millis() - g_last_rx_attempt_ms >= kRxRetryIntervalMs) {
            --g_rx_retries;
            startRadioRx(true);
        }
        return;
    }
    if (!g_rx_flag) return;
    g_rx_flag = false;

    uint8_t buf[256];
    const size_t len = radio.getPacketLength();
    const int16_t state = radio.readData(buf, len);
    const float rssi = state == RADIOLIB_ERR_NONE ? radio.getRSSI() : 0.0f;
    const float snr = state == RADIOLIB_ERR_NONE ? radio.getSNR() : 0.0f;

    // El siguiente paquete puede llegar mientras se escribe el anterior por USB.
    g_rx_retries = kRxRetryLimit;
    startRadioRx(true);

    if (state == RADIOLIB_ERR_NONE) {
        processFrame(buf, len, rssi, snr);
    } else if (state == RADIOLIB_ERR_CRC_MISMATCH) {
        g_rx_err++;
        Serial.printf("[rx] CRC PHY mismatch (errs=%lu)\n",
                      static_cast<unsigned long>(g_rx_err));
    } else {
        g_rx_err++;
        Serial.printf("[rx] err code=%d (errs=%lu)\n",
                      state, static_cast<unsigned long>(g_rx_err));
    }
}

void loop() {
    // Se recoge la recepción pendiente antes de cambiar la radio a TX.
    pollRadioRx();
    pollInput();
    pollRadioRx();
    pollOledStatus();
    if (g_prg.poll(digitalRead(kPinPrg) == LOW, millis(), g_oled_state == OledState::hotspot)) {
        Serial.println(F("[wifi] retry"));
    }
    delay(2);
}
