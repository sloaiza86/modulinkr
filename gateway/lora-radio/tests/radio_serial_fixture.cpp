// Comprueba el protocolo serie y la pantalla con SX1262 y OLED simulados.
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <iostream>
#include <string>
#include <vector>

#define IRAM_ATTR
#define F(text) text
#define PROGMEM
#include "../src/oled_fonts.h"
constexpr int LOW = 0, HIGH = 1, OUTPUT = 1, INPUT_PULLUP = 2, HSPI = 1;
constexpr int LORA_CR_DENOM = 5, LORA_SYNC_WORD = 0x12;
constexpr int RADIOLIB_ERR_NONE = 0, RADIOLIB_ERR_CRC_MISMATCH = -7;
using String = std::string;

uint32_t test_time = 0;
uint32_t millis() { return test_time; }
void delay(uint32_t ms) { test_time += ms; }
uint64_t esp_timer_get_time() { return uint64_t(test_time) * 1000; }
struct AppDescription { uint8_t app_elf_sha256[32] = {}; } test_description;
const AppDescription* esp_ota_get_app_description() { return &test_description; }
void pinMode(int, int) {}
void digitalWrite(int, int) {}
int test_prg_level = HIGH;
int digitalRead(int) { return test_prg_level; }

using nvs_handle_t = int;
using esp_err_t = int;
constexpr int ESP_OK = 0, ESP_ERR_NVS_NOT_FOUND = 1, NVS_READONLY = 1, NVS_READWRITE = 2;
constexpr int kDelayHandle = 1, kLocaleHandle = 2, kCommitError = 2, kInvalidLength = 3;
bool test_storage_available = true;
bool test_commit_fails = false;
int test_stored_delay = -1, test_pending_delay = -1, test_storage_writes = 0;
std::string test_stored_locale, test_pending_locale;
int test_locale_writes = 0;
int nvs_open(const char* name, int mode, nvs_handle_t* handle) {
    if (!test_storage_available) return ESP_ERR_NVS_NOT_FOUND;
    const bool locale = std::strcmp(name, "oled") == 0;
    assert(locale || std::strcmp(name, "serialboot") == 0);
    const bool missing = locale ? test_stored_locale.empty() : test_stored_delay < 0;
    if (mode == NVS_READONLY && missing) return ESP_ERR_NVS_NOT_FOUND;
    *handle = locale ? kLocaleHandle : kDelayHandle;
    return ESP_OK;
}
int nvs_get_u8(nvs_handle_t handle, const char* key, uint8_t* result) {
    assert(handle == kDelayHandle && std::strcmp(key, "delay_s") == 0);
    if (test_stored_delay < 0) return ESP_ERR_NVS_NOT_FOUND;
    *result = static_cast<uint8_t>(test_stored_delay);
    return ESP_OK;
}
int nvs_set_u8(nvs_handle_t handle, const char* key, uint8_t seconds) {
    assert(handle == kDelayHandle && std::strcmp(key, "delay_s") == 0);
    test_pending_delay = seconds;
    ++test_storage_writes;
    return ESP_OK;
}
int nvs_get_str(nvs_handle_t handle, const char* key, char* result, size_t* size) {
    assert(handle == kLocaleHandle && std::strcmp(key, "locale") == 0);
    if (test_stored_locale.empty()) return ESP_ERR_NVS_NOT_FOUND;
    const auto required = test_stored_locale.size() + 1;
    if (*size < required) return kInvalidLength;
    std::memcpy(result, test_stored_locale.c_str(), required);
    *size = required;
    return ESP_OK;
}
int nvs_set_str(nvs_handle_t handle, const char* key, const char* value) {
    assert(handle == kLocaleHandle && std::strcmp(key, "locale") == 0);
    test_pending_locale = value;
    ++test_locale_writes;
    return ESP_OK;
}
int nvs_commit(nvs_handle_t handle) {
    if (test_commit_fails) return kCommitError;
    if (handle == kLocaleHandle) test_stored_locale = test_pending_locale;
    else test_stored_delay = test_pending_delay;
    return ESP_OK;
}
void nvs_close(nvs_handle_t handle) {
    if (handle == kLocaleHandle) test_pending_locale.clear();
    else test_pending_delay = -1;
}

struct TestSerial {
    std::string output;
    std::deque<unsigned char> incoming;
    uint32_t firstOutputAt = UINT32_MAX;
    void (*on_hex_byte)() = nullptr;
    void (*on_oled_ack)() = nullptr;
    operator bool() const { return true; }
    int available() { return static_cast<int>(incoming.size()); }
    int read() {
        if (incoming.empty()) return -1;
        const auto value = incoming.front();
        incoming.pop_front();
        return value;
    }
    void begin(int) {}
    void setRxBufferSize(size_t) {}
    void markOutput() { if (firstOutputAt == UINT32_MAX) firstOutputAt = test_time; }
    void println(const char* line = "") { markOutput(); output += std::string(line) + "\n"; }
    void write(const uint8_t* data, size_t size) {
        if (size) markOutput();
        output.append(reinterpret_cast<const char*>(data), size);
    }
    void printf(const char* format, ...) __attribute__((format(printf, 2, 3))) {
        markOutput();
        char line[1024];
        va_list args;
        va_start(args, format);
        const int count = vsnprintf(line, sizeof(line), format, args);
        va_end(args);
        assert(count >= 0 && size_t(count) < sizeof(line));
        output += line;
        if (on_hex_byte && std::string(format) == "%02X") {
            const auto callback = on_hex_byte;
            on_hex_byte = nullptr;
            callback();
        }
        if (on_oled_ack && std::strncmp(format, "[oled] ", 6) == 0) on_oled_ack();
    }
} Serial;

enum { TEXT_ALIGN_LEFT, TEXT_ALIGN_CENTER, TEXT_ALIGN_RIGHT };

struct SSD1306Wire {
    struct Text { int x, y; const uint8_t* font; int alignment; String value; };
    struct Symbol { int x, y, width, height; const uint8_t* bits; };
    struct Line { int x, y, width; };
    struct Frame {
        uint32_t drawn_at = 0;
        std::vector<Text> text;
        std::vector<Symbol> symbols;
        std::vector<Line> lines;
    };
    Frame pending;
    std::vector<Frame> frames;
    const uint8_t* font = Fixed_6x10;
    int alignment = TEXT_ALIGN_LEFT;
    SSD1306Wire(int, int, int) {}
    void init() {}
    void clear() { pending = {}; }
    void display() { pending.drawn_at = test_time; frames.push_back(pending); }
    void flipScreenVertically() {}
    void setFont(const uint8_t* selected) { font = selected; }
    void setTextAlignment(int selected) { alignment = selected; }
    uint16_t getStringWidth(const char* value, uint16_t count) const {
        uint16_t width = 0;
        for (uint16_t index = 0; index < count; ++index) {
            unsigned code = static_cast<uint8_t>(value[index]);
            if ((code == 0xc2 || code == 0xc3) && index + 1 < count) {
                code = ((code & 0x1f) << 6) | (static_cast<unsigned>(value[++index]) & 0x3f);
            }
            width += font[7 + 4 * (code - font[2])];
        }
        return width;
    }
    uint16_t getStringWidth(const String& value) const { return getStringWidth(value.c_str(), value.size()); }
    void drawString(int x, int y, const String& value) { pending.text.push_back({x, y, font, alignment, value}); }
    void drawHorizontalLine(int x, int y, int width) { pending.lines.push_back({x, y, width}); }
    void drawXbm(int x, int y, int width, int height, const uint8_t* bits) {
        assert(width > 0 && height > 0);
        const size_t bytes = ((width + 7) / 8) * height;
        assert(std::any_of(bits, bits + bytes, [](uint8_t value) { return value != 0; }));
        pending.symbols.push_back({x, y, width, height, bits});
    }
};
struct SPIClass {
    explicit SPIClass(int) {}
    void begin(int, int, int, int) {}
};
struct Module { Module(int, int, int, int, SPIClass&) {} };
const int16_t kChipFailure = -21;
struct SX1262 {
    SX1262(Module*) {}
    void (*irq)() = nullptr;
    std::vector<std::string> calls;
    std::deque<int16_t> sf_results, power_results, receive_results;
    int8_t power = 0;
    int16_t begin_result = 0;
    int16_t transmit_result = 0;
    std::vector<uint8_t> sent_frame;
    float frequency = 869.525f;
    uint8_t sf = 7;
    int bw = 125;

    static int16_t next(std::deque<int16_t>& values) {
        if (values.empty()) return 0;
        const auto value = values.front();
        values.pop_front();
        return value;
    }
    int16_t begin(float hz_mhz, float bandwidth, uint8_t factor, uint8_t, uint8_t,
                  int8_t dbm, uint16_t, float, bool) {
        calls.emplace_back("begin");
        frequency = hz_mhz;
        bw = int(bandwidth);
        sf = factor;
        power = dbm;
        return begin_result;
    }
    int16_t setOutputPower(int8_t dbm) {
        calls.emplace_back("power");
        power = dbm;
        return next(power_results);
    }
    void setDio1Action(void (*action)()) { irq = action; }
    int16_t standby() { calls.emplace_back("standby"); return 0; }
    int16_t setFrequency(float value) { calls.emplace_back("frequency"); frequency = value; return 0; }
    int16_t setSpreadingFactor(uint8_t value) {
        calls.emplace_back("sf");
        const auto result = next(sf_results);
        if (!result) sf = value;
        return result;
    }
    int16_t setBandwidth(float value) { calls.emplace_back("bw"); bw = int(value); return 0; }
    int16_t startReceive() { calls.emplace_back("listen"); return next(receive_results); }
    size_t getPacketLength() { return 13; }
    int16_t readData(uint8_t* frame, size_t len) {
        calls.emplace_back("read");
        std::fill_n(frame, len, uint8_t{1});
        return 0;
    }
    float getRSSI() { return -60; }
    float getSNR() { return 4; }
    int16_t transmit(uint8_t* frame, size_t len) {
        calls.emplace_back("transmit");
        sent_frame.assign(frame, frame + len);
        irq();
        return transmit_result;
    }
};

#include "../src/main.cpp"

const std::string id = "1234567890abcdef";
const std::string query = "RADIO " + id + " ";
const std::string tx = "TX " + id + " ";
const std::string defaults = "1 869525000 7 125 10 HF";
const std::string changed = "2 868100000 12 250 20 HF";
const std::string frame(26, '1');

std::string command(std::string input) {
    Serial.output.clear();
    handleInLine(input.data(), input.size());
    return Serial.output;
}

std::string profile(const std::string& fields, int status, int rx, int valid = 1,
                    int power = 10, const std::string& band = "HF") {
    return "[radio] id=" + id + " " + fields + " status=" + std::to_string(status) +
           " rx=" + std::to_string(rx) + " valid=" + std::to_string(valid) +
           " tx_dbm=" + std::to_string(valid ? power : 0) + " band=" + (valid ? band : "NONE") + "\n";
}

const std::string old_values = "net_id=1 freq_hz=869525000 sf=7 bw_khz=125";
const std::string new_values = "net_id=2 freq_hz=868100000 sf=12 bw_khz=250";
const std::string unknown = "net_id=0 freq_hz=0 sf=0 bw_khz=0";

void checkReceipt(std::string line, size_t len, int result, int rx, unsigned total) {
    const auto expected = "[tx] id=" + id + " len=" + std::to_string(len) + " tx=" +
        std::to_string(result) + " rx=" + std::to_string(rx) + " total=" + std::to_string(total) + "\n";
    assert(line.size() >= expected.size() && line.compare(line.size() - expected.size(), expected.size(), expected) == 0);
}

void testCommands() {
    setup();
    pollRadioRx();
    checkReceipt(command(tx + frame), 13, kRadioUnavailable, kRadioUnavailable, 0);
    for (const auto& bad : {"1 869525000 7 125", "0 869525000 7 125 10 HF", "255 869525000 7 125 10 HF",
                            "1 869525000 6 125 10 HF", "1 869525000 13 125 10 HF",
                            "1 869525000 7 124 10 HF", "1 869525000 7 125 10 HF extra",
                            "4294967297 869525000 7 125 10 HF", "1 869525000 7", "1 -1 7 125 10 HF",
                            "1 869525000 7 125 1 HF", "1 869525000 7 125 23 HF", "1 869525000 7 125 10",
                            "1 869525000 7 125 10 LF", "1 490000000 7 125 10 HF", "1 869525000 7 125 10 hf"}) {
        assert(command(query + bad) == profile(unknown, kInvalidCommand, kRadioUnavailable, 0));
    }
    assert(radio.calls.empty());
    assert(command(query + defaults) == profile(old_values, 0, 0));
    assert(radio.calls == std::vector<std::string>({"begin","listen"}));
    assert(radio.power == 10);
    radio.calls.clear();
    assert(command(query + defaults) == profile(old_values, 0, 0));
    assert(command("FW?").find("[fw] version=") == 0);
    for (const auto& bad_id : {std::string(""), id.substr(1), id+"0", std::string("1234567890abcdeF")}) {
        assert(command("TX " + bad_id + " " + frame).empty());
        assert(command("RADIO " + bad_id + " " + defaults).empty());
    }
    assert(command(query + defaults + std::string(1, '\0') + "extra").empty());
    checkReceipt(command(tx + std::string(24, '0')), 12, kInvalidCommand, 0, 0);
    checkReceipt(command(tx + std::string(486, '0')), 0, kInvalidCommand, 0, 0);
    checkReceipt(command(tx + std::string(27, '0')), 0, kInvalidCommand, 0, 0);
    checkReceipt(command(tx + std::string(26, 'g')), 0, kInvalidCommand, 0, 0);
    assert(radio.calls.empty());
    assert(command(query + "1 869525000 7 125 10 LF") == profile(old_values, kInvalidCommand, 0));
    checkReceipt(command(tx + frame), 13, kRadioUnavailable, 0, 0);
    for (const std::string band : {"LF", "HF"}) {
        const int low = band == "LF" ? 470000000 : 863000000;
        const int high = band == "LF" ? 510000000 : 928000000;
        for (const int width : {125, 250, 500}) {
            for (const int offset : {1, -1}) {
                const int center = (offset > 0 ? low : high) + offset * width * 500;
                const int dbm = offset > 0 ? 2 : 22;
                const auto fields = "net_id=254 freq_hz=" + std::to_string(center) +
                                    " sf=12 bw_khz=" + std::to_string(width);
                const auto suffix = " 12 " + std::to_string(width) + " " + std::to_string(dbm) + " " + band;
                const auto request = query + "254 " + std::to_string(center) + suffix;
                assert(command(request) == profile(fields, 0, 0, 1, dbm, band));
                assert(radio.power == dbm);
                radio.calls.clear();
                assert(command(query + "254 " + std::to_string(center - offset) + suffix) ==
                       profile(fields, kInvalidCommand, 0, 1, dbm, band));
                assert(command(request) == profile(fields, 0, 0, 1, dbm, band));
                assert(radio.calls.empty());
            }
        }
    }
    checkReceipt(command(tx + std::string(484, 'A')), 242, 0, 0, 1);
    assert(radio.sent_frame == std::vector<uint8_t>(242, 0xaa));
}

void testIrq() {
    setup();
    command(query + defaults);
    radio.calls.clear();
    radio.irq();
    checkReceipt(command(tx + frame), 13, 0, 0, 1);
    assert(radio.calls == std::vector<std::string>({"read","listen","transmit","listen"}));
    assert(g_rx_count == 1);
    pollRadioRx();
    assert(g_rx_count == 1);
    radio.irq();
    pollRadioRx();
    assert(g_rx_count == 2);
}

void testIrqDuringUsbDump() {
    setup();
    command(query + defaults);
    radio.calls.clear();
    Serial.output.clear();
    Serial.on_hex_byte = [] {
        assert(radio.calls == std::vector<std::string>({"read","listen"}));
        radio.irq();
    };
    radio.irq();
    pollRadioRx();
    assert(g_rx_count == 1 && g_rx_flag);
    pollRadioRx();
    assert(g_rx_count == 2 && !g_rx_flag);
    assert(radio.calls == std::vector<std::string>({"read","listen","read","listen"}));
    assert(Serial.output.find("[rx] #1 len=13 rssi=-60.0 snr=4.0") == 0);
    assert(Serial.output.find("[rx] #2 len=13 rssi=-60.0 snr=4.0") != std::string::npos);
}

void testRecovery() {
    setup();
    command(query + defaults);
    radio.receive_results = {kChipFailure, kChipFailure, kChipFailure, kChipFailure, 0};
    checkReceipt(command(tx + frame), 13, 0, kChipFailure, 1);
    radio.calls.clear();
    checkReceipt(command(tx + frame), 13, kRadioUnavailable, kChipFailure, 1);
    delay(kRxRetryIntervalMs - 1);
    pollRadioRx();
    assert(radio.calls.empty());
    delay(1);
    for (unsigned i = 0; i < 8; ++i) {
        pollRadioRx();
        delay(kRxRetryIntervalMs);
    }
    assert(radio.calls == std::vector<std::string>(3, "listen"));
    assert(command(query + defaults) == profile(old_values, 0, 0));
    radio.transmit_result = kChipFailure;
    checkReceipt(command(tx + frame), 13, kChipFailure, 0, 1);

    radio.receive_results = {kChipFailure, 0};
    radio.irq();
    Serial.output.clear();
    pollRadioRx();
    assert(Serial.output.find("[radio-rx] status=-21\n") != std::string::npos);
    Serial.output.clear();
    delay(kRxRetryIntervalMs);
    pollRadioRx();
    assert(Serial.output == "[radio-rx] status=0\n");
    assert(g_tx_count == 1);
}

void testProfiles() {
    setup();
    command(query + defaults);
    radio.calls.clear();
    radio.sf_results = {kChipFailure, 0};
    assert(command(query + changed) == profile(old_values, kChipFailure, 0));
    assert(radio.calls == std::vector<std::string>({"standby","frequency","sf",
                                                    "standby","frequency","sf","bw","power","listen"}));
    assert(radio.frequency == static_cast<float>(869525000) / 1.0e6f && radio.sf == 7 && radio.bw == 125);
    checkReceipt(command(tx + frame), 13, kRadioUnavailable, 0, 0);

    assert(command(query + "1 869525000 7 125 22 HF") == profile(old_values, 0, 0, 1, 22));
    assert(radio.power == 22);
    radio.power_results = {kChipFailure, 0};
    assert(command(query + changed) == profile(old_values, kChipFailure, 0, 1, 22));
    assert(radio.power == 22 && radio.sf == 7 && radio.bw == 125);
    checkReceipt(command(tx + frame), 13, kRadioUnavailable, 0, 0);
    radio.sf_results = {kChipFailure, -42};
    assert(command(query + changed).find(profile(unknown, kChipFailure, kRadioUnavailable, 0)) != std::string::npos);
    checkReceipt(command(tx + frame), 13, kRadioUnavailable, kRadioUnavailable, 0);
    radio.calls.clear();
    radio.irq();
    pollRadioRx();
    assert(radio.calls.empty());
    radio.receive_results = {kChipFailure, 0};
    assert(command(query + changed) == profile(new_values, 0, kChipFailure, 1, 20));
    checkReceipt(command(tx + frame), 13, kRadioUnavailable, kChipFailure, 0);
    delay(kRxRetryIntervalMs);
    Serial.output.clear();
    pollRadioRx();
    assert(Serial.output == "[radio-rx] status=0\n");
    assert(command(query + changed) == profile(new_values, 0, 0, 1, 20));
    checkReceipt(command(tx + frame), 13, 0, 0, 1);
}

void testInitialization() {
    radio.begin_result = kChipFailure;
    setup();
    assert(command("FW?").find("[fw] version=") == 0);
    assert(command(query + defaults).find(profile(unknown, kChipFailure, kRadioUnavailable, 0)) != std::string::npos);
    checkReceipt(command(tx + frame), 13, kRadioUnavailable, kRadioUnavailable, 0);
    radio.begin_result = 0;
    assert(command(query + "1 490000000 12 500 2 LF") ==
           profile("net_id=1 freq_hz=490000000 sf=12 bw_khz=500", 0, 0, 1, 2, "LF"));
    assert(radio.power == 2 && radio.frequency == 490.0f && radio.sf == 12 && radio.bw == 500);
    radio.calls.clear();
    setup();
    checkReceipt(command(tx + frame), 13, kRadioUnavailable, kRadioUnavailable, 0);
    assert(radio.calls.empty());
}

void testStartupDelay() {
    const auto restart = [](uint32_t expected) {
        test_time = 0;
        Serial.output.clear();
        Serial.firstOutputAt = UINT32_MAX;
        setup();
        assert(Serial.firstOutputAt == expected);
        assert(Serial.output.find("event=init.firmware") != std::string::npos);
    };
    const auto set_delay = "STARTUP " + id + " ";
    const auto receipt = [](int status, int seconds) {
        return "[startup] id=" + id + " status=" + std::to_string(status) +
            " delay_s=" + std::to_string(seconds) + "\n";
    };
    restart(5340);
    assert(command(set_delay + "5") == receipt(0, 5));
    assert(test_storage_writes == 0);
    assert(command(set_delay + "0") == receipt(0, 0));
    restart(340);
    assert(command(set_delay + "20") == receipt(0, 20));
    restart(20340);
    for (const char* invalid : {"-1", "21", "1.5", "42949672960", "5 extra", ""}) {
        assert(command(set_delay + invalid) == receipt(kInvalidCommand, 20));
    }
    assert(test_storage_writes == 2);
    test_commit_fails = true;
    assert(command(set_delay + "7") == receipt(kStartupStorageUnavailable, 20));
    restart(20340);
    test_storage_available = false;
    restart(5340);
    assert(command(set_delay + "7") == receipt(kStartupStorageUnavailable, 5));
}

const std::string oled_operating = "OLED_ACCESS https://192.0.2.10:9445 3 5";
const std::string oled_no_ip = "OLED_ACCESS -";
const std::string oled_operating_wide = "OLED_ACCESS https://255.255.255.255:65535 254 254";
constexpr char kOledWifiConnecting[] = "OLED_WIFI_CONNECTING";
const std::string hotspot_test_key = "WWWW-WWWW-WWWWW";
const std::string oled_hotspot = "WIFI_AP ML-EEEEEE\thttps://10.42.0.1:9445\t" + hotspot_test_key;

using OledPixels = std::array<bool, 128 * 64>;

void markPixel(OledPixels& pixels, int x, int y) {
    if (!(x >= 0 && x < 128 && y >= 0 && y < 64)) fprintf(stderr, "pixel %d,%d (%s)\n", x, y, g_oled_locale->tag);
    assert(x >= 0 && x < 128 && y >= 0 && y < 64);
    const auto index = y * 128 + x;
    if (pixels[index]) fprintf(stderr, "overlap %d,%d (%s)\n", x, y, g_oled_locale->tag);
    assert(!pixels[index]);
    pixels[index] = true;
}

void markText(OledPixels& pixels, const SSD1306Wire::Text& draw) {
    const auto* font = draw.font;
    std::vector<const uint8_t*> glyphs;
    int width = 0;
    for (size_t offset = 0; offset < draw.value.size();) {
        unsigned code = static_cast<uint8_t>(draw.value[offset++]);
        if (code == 0xc2 || code == 0xc3) {
            assert(offset < draw.value.size());
            const unsigned tail = static_cast<uint8_t>(draw.value[offset++]);
            assert((tail & 0xc0) == 0x80);
            code = ((code & 0x1f) << 6) | (tail & 0x3f);
        } else {
            assert(code < 0x80);
        }
        assert(code >= font[2] && code < unsigned(font[2]) + font[3]);
        const auto* glyph = font + 4 + 4 * (code - font[2]);
        assert(glyph[3] && (code == ' ' || glyph[2]));
        glyphs.push_back(glyph);
        width += glyph[3];
    }
    int x = draw.x;
    if (draw.alignment == TEXT_ALIGN_CENTER) x -= width / 2;
    if (draw.alignment == TEXT_ALIGN_RIGHT) x -= width;
    if (!(x >= 0 && x + width <= 128)) fprintf(stderr, "overflow %s x=%d width=%d\n", draw.value.c_str(), x, width);
    assert(x >= 0 && x + width <= 128);
    const int pages = (font[1] + 7) / 8;
    const auto* glyph_data = font + 4 + 4 * font[3];
    for (const auto* glyph : glyphs) {
        const int start = glyph[0] * 256 + glyph[1];
        for (int byte = 0; byte < glyph[2]; ++byte) {
            const auto bits = glyph_data[start + byte];
            for (int bit = 0; bit < 8; ++bit) {
                if (bits & (1 << bit)) markPixel(pixels, x + byte / pages, draw.y + 8 * (byte % pages) + bit);
            }
        }
        x += glyph[3];
    }
}

OledPixels renderPixels(const SSD1306Wire::Frame& frame) {
    OledPixels pixels{};
    for (const auto& line : frame.lines) {
        for (int x = line.x; x < line.x + line.width; ++x) markPixel(pixels, x, line.y);
    }
    for (const auto& draw : frame.text) markText(pixels, draw);
    for (const auto& icon : frame.symbols) {
        for (int y = 0; y < icon.height; ++y) {
            for (int x = 0; x < icon.width; ++x) {
                if (icon.bits[y * ((icon.width + 7) / 8) + x / 8] & (1 << (x % 8))) {
                    markPixel(pixels, icon.x + x, icon.y + y);
                }
            }
        }
    }
    return pixels;
}

void expectOled(const std::vector<String>& text, const uint8_t* logo, bool access_footer = false) {
    const auto& frame = display.frames.back();
    assert(frame.text.size() == text.size());
    for (size_t i = 0; i < text.size(); ++i) assert(frame.text[i].value == text[i]);
    assert(frame.symbols.size() == 1 && frame.symbols.front().bits == logo);
    const auto& mark = frame.symbols.front();
    assert(mark.x == (logo == oled_brand::kQ0 ? 4 : (128 - mark.width) / 2));
    assert(frame.lines.size() == (access_footer ? 1u : 0u));
    if (access_footer) {
        const auto& line = frame.lines.front();
        assert(line.x == 3 && line.y == 41 && line.width == 122);
        const auto& host = frame.text.back();
        const auto ink = oled_text::measure(host.font, host.value.data(), host.value.size());
        assert(host.x + ink.left + ink.width == 125);
        assert(host.y + ink.top == 47 || host.y + ink.top == 55);
    }
    renderPixels(frame);
}

void expectWrappedOled(const String& message, const std::vector<String>& prefix,
                       const std::vector<String>& suffix, const uint8_t* logo) {
    const auto& draws = display.frames.back().text;
    if (draws.size() < prefix.size() + suffix.size() + 1) fprintf(stderr, "missing %s (%s)\n", message.c_str(), g_oled_locale->tag);
    assert(draws.size() == prefix.size() + suffix.size() + 1 ||
           draws.size() == prefix.size() + suffix.size() + 2);
    std::vector<String> expected = prefix;
    const auto first = prefix.size();
    expected.push_back(draws[first].value);
    String actual = draws[first].value;
    if (draws.size() == prefix.size() + suffix.size() + 2) {
        expected.push_back(draws[first + 1].value);
        actual += message.find('\n') == String::npos ? " " : "\n";
        actual += draws[first + 1].value;
    }
    assert(actual == message);
    expected.insert(expected.end(), suffix.begin(), suffix.end());
    expectOled(expected, logo, !suffix.empty());
}

void expectBoot(const String& label) {
    expectWrappedOled(label, {}, {}, oled_brand::kT1Large);
    for (const auto& line : display.frames.back().text) {
        assert(line.font == Fixed_6x10);
        const auto bounds = oled_text::measure(line.font, line.value.data(), line.value.size());
        assert(line.x + bounds.left == (128 - bounds.width) / 2);
    }
}

void expectOledAddress(const String& host) {
    const auto& draws = display.frames.back().text;
    const auto draw = std::find_if(draws.begin(), draws.end(),
        [&host](const auto& item) { return item.value == host; });
    assert(draw != draws.end());
    const auto ink = oled_text::measure(draw->font, host.data(), host.size());
    assert(draw->x + ink.left + ink.width == 128 - 3);
    if (wifi_controls::validIp(host.c_str())) assert(draw->font == Arimo_16);
}

void expectOperating(const String& host) {
    if (g_oled_node_count.available) {
        char count[16];
        snprintf(count, sizeof(count), g_oled_locale->node_count,
                 g_oled_node_count.online, g_oled_node_count.total);
        expectOled({g_oled_locale->online_nodes.first, g_oled_locale->online_nodes.second, count, host},
                   oled_brand::kT1Compact, true);
    } else {
        expectOled({g_oled_locale->online_nodes.first, g_oled_locale->online_nodes.second, g_oled_locale->no_data, host},
                   oled_brand::kT1Compact, true);
    }
    expectOledAddress(host);
}

void expectGateway(const String& title, const String& detail = "") {
    if (title == g_oled_locale->gateway_starting) {
        expectBoot(title);
    } else if (detail.empty() || (title == g_oled_locale->no_response && !g_oled_address[0])) {
        expectOled({"Gateway", title}, oled_brand::kT1Compact);
    } else {
        expectWrappedOled(detail, {"Gateway", title}, {},
                          title == g_oled_locale->no_network ? oled_brand::kQ0 : oled_brand::kT1Compact);
    }
}

void expectHotspot(const String& title, const String& password_label, const String& retry) {
    expectOled({title, "ML-EEEEEE", password_label, hotspot_test_key, "10.42.0.1", retry}, oled_brand::kQ0);
    expectOledAddress("10.42.0.1");
}

void expectRadioUnavailable(const oled_locale::Messages& copy) {
    expectOled({copy.radio_unavailable.first, copy.radio_unavailable.second}, oled_brand::kT1Compact);
    assert(display.frames.back().text.back().font == Arimo_16);
}

void expectNoHotspotKey() {
    assert(Serial.output.find(hotspot_test_key) == std::string::npos);
    for (char byte : g_hotspot_password) assert(byte == '\0');
}

void testOledStartupAndOperating() {
    setup();
    expectBoot("Iniciando la radio LoRa");
    assert(display.frames.front().drawn_at == 140);
    assert(display.frames.front().drawn_at < Serial.firstOutputAt);
    command(query + defaults);
    command(oled_operating);
    expectOperating("192.0.2.10");
    command("OLED_ACCESS https://192.0.2.10:9445 4 5");
    expectOled({"Nodos", "en línea", "4 de 5", "192.0.2.10"}, oled_brand::kT1Compact, true);
    const size_t updated = display.frames.size();
    command("OLED_ACCESS https://192.0.2.10:9445 6 5");
    assert(display.frames.size() == updated);
    command("OLED_ACCESS https://192.0.2.10:9445 -");
    expectOperating("192.0.2.10");
    command(oled_operating);
    const size_t operating = display.frames.size();
    delay(10000);
    command(oled_operating);
    assert(display.frames.size() == operating);
    const auto refreshed_at = millis();
    delay(19998);
    assert(command("FW?").find("[fw] version=") == 0);
    assert(command(query + defaults) == profile(old_values, 0, 0));
    command("OLED Network\tRed ModuLinkr\t999.0.0.1\t7\t3");
    command(oled_operating + "\textra");
    loop();
    assert(millis() == refreshed_at + 20000 && display.frames.size() == operating);
    loop();
    expectGateway("Sin respuesta", "Abre el visor web");
    const size_t disconnected = display.frames.size();
    delay(20000);
    loop();
    assert(display.frames.size() == disconnected);
    command(oled_no_ip);
    expectGateway("Sin conexión", "Comprueba la conexión de red");
    command("OLED_ACCESS https://[2001:db8::1]:9445 -");
    expectOperating("2001:db8::1");
    const String host = "administracion.red-de-integracion.example";
    command("OLED_ACCESS https://" + host + ":9445 -");
    const auto& draws = display.frames.back().text;
    assert(draws.size() == 5 && draws[3].value + draws[4].value == host);
    expectOled({"Nodos", "en línea", "Sin datos", draws[3].value, draws[4].value}, oled_brand::kT1Compact, true);
    expectOledAddress(draws[3].value);
    expectOledAddress(draws[4].value);
}

void pressPrg() {
    test_prg_level = LOW;
    loop();
    delay(40);
    loop();
    test_prg_level = HIGH;
    loop();
    delay(40);
    loop();
}

void testOledHotspot() {
    setup();
    auto status_input = oled_hotspot;
    handleInLine(status_input.data(), status_input.size());
    assert(std::all_of(status_input.begin() + 8, status_input.end(), [](char byte) { return byte == '\0'; }));
    expectHotspot("Conéctate a la red Wi-Fi", "Contraseña", "PRG: reintentar Wi-Fi");
    assert(Serial.output.find(hotspot_test_key) == std::string::npos);
    const size_t hotspot = display.frames.size();
    command(oled_hotspot);
    assert(display.frames.size() == hotspot);
    command(oled_hotspot + "\textra");
    assert(display.frames.size() == hotspot && Serial.output.find(hotspot_test_key) == std::string::npos);
    Serial.output.clear();
    pressPrg();
    assert(Serial.output == "[wifi] retry\n");
    command(oled_operating);
    expectOperating("192.0.2.10");
    expectNoHotspotKey();
    Serial.output.clear();
    pressPrg();
    assert(Serial.output.empty());
    command(oled_hotspot);
    delay(20000);
    loop();
    expectGateway("Sin respuesta", "Abre el visor web");
    expectNoHotspotKey();
    const String host = "administracion.red-de-integracion.example";
    command("WIFI_AP ML-EEEEEE\thttps://" + host + ":9445\t" + hotspot_test_key);
    const auto& draws = display.frames.back().text;
    assert(draws.size() == 7 && draws[4].value + draws[5].value == host);
    expectOled({"Conéctate a la red Wi-Fi", "ML-EEEEEE", "Contraseña", hotspot_test_key,
                draws[4].value, draws[5].value, "PRG: reintentar Wi-Fi"}, oled_brand::kQ0);
}

void testOledWifiConnecting() {
    setup();
    const auto& copy = oled_locale::kDefault;
    command(oled_hotspot);
    const size_t hotspot = display.frames.size();
    command(std::string(kOledWifiConnecting) + " extra");
    command(std::string(kOledWifiConnecting) + "\textra");
    assert(display.frames.size() == hotspot);
    assert(std::string(g_hotspot_password) == hotspot_test_key);

    command(kOledWifiConnecting);
    expectBoot(copy.wifi_connecting);
    expectOled({"Conectando a", "la red Wi-Fi"}, oled_brand::kT1Large);
    expectNoHotspotKey();
    const auto connecting = display.frames.size();
    delay(10000);
    command(kOledWifiConnecting);
    assert(display.frames.size() == connecting);
    const auto refreshed_at = millis();
    Serial.output.clear();
    pressPrg();
    assert(Serial.output.empty());
    delay(kOledStatusTimeoutMs - (millis() - refreshed_at) - 1);
    pollOledStatus();
    assert(display.frames.size() == connecting);
    delay(1);
    pollOledStatus();
    expectGateway(copy.no_response, copy.disconnect_action);
    command(oled_operating);
    expectOperating("192.0.2.10");
}

void testOledRestart() {
    setup();
    command(query + defaults);
    test_time = UINT32_MAX - 1000;
    command(oled_hotspot);
    const size_t hotspot = display.frames.size();
    assert(command("OLED_RESTART " + id.substr(1)).find("[oled]") == std::string::npos);
    assert(command("OLED_RESTART " + id + " extra").find("[oled]") == std::string::npos);
    assert(display.frames.size() == hotspot);
    Serial.on_oled_ack = [] { expectGateway(oled_locale::kDefault.gateway_starting); };
    const auto response = command("OLED_RESTART " + id);
    Serial.on_oled_ack = nullptr;
    const auto ack = "[oled] id=" + id + " state=restarting\n";
    assert(response.size() >= ack.size() && response.compare(response.size() - ack.size(), ack.size(), ack) == 0);
    expectNoHotspotKey();
    const auto restarting = display.frames.size();
    delay(89998);
    command("FW?");
    command(query + defaults);
    loop();
    assert(display.frames.size() == restarting);
    loop();
    expectGateway("Sin respuesta", "Abre el visor web");
}

void testOledRadioInitFailure() {
    const auto& copy = oled_locale::kDefault;
    radio.begin_result = kChipFailure;
    setup();
    assert(display.frames.size() >= 1);
    assert(display.frames.front().text.front().value == copy.starting);
    command(query + defaults);
    loop();
    expectRadioUnavailable(copy);
    assert(command(query + defaults).find(profile(unknown, kChipFailure, kRadioUnavailable, 0)) != std::string::npos);
    command(oled_operating);
    expectRadioUnavailable(copy);
    delay(kOledStatusTimeoutMs);
    pollOledStatus();
    expectGateway(copy.no_response, copy.disconnect_action);
}

void testOledRadioRecovery() {
    setup();
    const auto& copy = oled_locale::kDefault;
    command(query + defaults);
    command(oled_operating);
    const size_t operating = display.frames.size();
    const auto status_at = g_oled_status_at;

    radio.receive_results = {kChipFailure, 0};
    checkReceipt(command(tx + frame), 13, 0, kChipFailure, 1);
    loop();
    assert(display.frames.size() == operating);
    delay(kRxRetryIntervalMs);
    loop();
    assert(display.frames.size() == operating);

    radio.receive_results.assign(kRxRetryLimit + 1, kChipFailure);
    checkReceipt(command(tx + frame), 13, 0, kChipFailure, 2);
    loop();
    assert(display.frames.size() == operating);
    for (unsigned attempt = 1; attempt <= kRxRetryLimit; ++attempt) {
        delay(kRxRetryIntervalMs);
        loop();
        if (attempt < kRxRetryLimit) assert(display.frames.size() == operating);
    }
    expectRadioUnavailable(copy);
    assert(g_oled_status_at == status_at);

    radio.receive_results = {kChipFailure, 0};
    command(query + defaults);
    loop();
    expectRadioUnavailable(copy);
    delay(kRxRetryIntervalMs);
    loop();
    expectOperating("192.0.2.10");
    assert(g_oled_status_at == status_at);

    radio.sf_results = {kChipFailure, -42};
    command(query + changed);
    loop();
    expectRadioUnavailable(copy);
    command(oled_operating_wide);
    expectRadioUnavailable(copy);
    command(kOledWifiConnecting);
    expectBoot(copy.wifi_connecting);
    command(oled_hotspot);
    expectHotspot(copy.join_setup_network, copy.password, copy.retry_wifi);
    command("OLED_RESTART " + id);
    expectGateway(copy.gateway_starting);
    expectNoHotspotKey();
    command(oled_operating_wide);
    expectRadioUnavailable(copy);
    command(query + changed);
    loop();
    expectOperating("255.255.255.255");
}

void testOledCatalogs() {
    constexpr std::array<const char*, 7> tags = {"es", "en", "ca", "ca-valencia", "eu", "gl", "oc-aranes"};
    static_assert(tags.size() == std::size(oled_locale::kMessages));
    setup();
    for (const char* tag : tags) {
        const auto* copy = oled_locale::find(tag);
        assert(copy);
        command(std::string("OLED_LOCALE ") + tag);
        setup();
        expectBoot(copy->starting);
        for (const String host : {"10.0.0.8", "192.168.123.254", "255.255.255.255"}) {
            const auto origin = "https://" + host + ":65535";
            command("OLED_SETUP " + origin + " 01234567 900");
            expectOled({copy->configure_gateway, copy->setup_code, "01234567", host}, oled_brand::kQ0, true);
            expectOledAddress(host);
            assert(display.frames.back().text[2].font == Arimo_16);
            command("OLED_INSTALLING " + origin);
            expectWrappedOled(copy->continue_setup, {}, {host}, oled_brand::kT1Compact);
            expectOledAddress(host);
            command("WIFI_AP ML-EEEEEE\t" + origin + "\t" + hotspot_test_key);
            expectOled({copy->join_setup_network, "ML-EEEEEE", copy->password, hotspot_test_key, host, copy->retry_wifi}, oled_brand::kQ0);
            expectOledAddress(host);
            assert(display.frames.back().text[3].font == Fixed_6x10);
            for (const char* counts : {"0 0", "0 1", "1 2", "254 254", "-"}) {
                command("OLED_ACCESS " + origin + " " + counts);
                assert(g_oled_node_count.available == (counts[0] != '-'));
                expectOperating(host);
                if (counts[0] != '-') assert(display.frames.back().text[2].font == Arimo_16);
            }
        }
        assert(g_oled_setup_code[0] == '\0');
        assert(Serial.output.find("01234567") == std::string::npos);
        command(oled_operating_wide);
        expectOperating("255.255.255.255");
        const String host = "administracion.red-de-integracion.example";
        const String origin = "https://" + host + ":9445";
        const String key = "QQQQ-QQQQ-QQQQQ";
        command("WIFI_AP ML-EEEEEE\t" + origin + "\t" + key);
        const auto& lines = display.frames.back().text;
        assert(lines.size() == 7 && lines[4].value + lines[5].value == host);
        expectOled({copy->join_setup_network, "ML-EEEEEE", copy->password, key,
                    lines[4].value, lines[5].value, copy->retry_wifi}, oled_brand::kQ0);
        command("OLED_SETUP " + origin + " 01234567 900");
        const auto& code = display.frames.back().text;
        assert(code.size() == 5 && code[3].value + code[4].value == host);
        expectOled({copy->configure_gateway, copy->setup_code, "01234567", code[3].value, code[4].value},
                   oled_brand::kQ0, true);
        command("OLED_INSTALLING " + origin);
        const auto& progress = display.frames.back().text;
        assert(progress.size() >= 3);
        const auto last = progress.size() - 1;
        assert(progress[last - 1].value + progress[last].value == host);
        expectWrappedOled(copy->continue_setup, {}, {progress[last - 1].value, progress[last].value},
                          oled_brand::kT1Compact);
        command("OLED_ACCESS " + origin + " 254 254");
        const auto& overview = display.frames.back().text;
        assert(overview.size() == 5 && overview[3].value + overview[4].value == host);
        expectOledAddress(overview[3].value);
        renderPixels(display.frames.back());
        command(oled_no_ip);
        expectGateway(copy->no_network, copy->check_network);
        command(oled_hotspot);
        expectHotspot(copy->join_setup_network, copy->password, copy->retry_wifi);
        command(kOledWifiConnecting);
        expectBoot(copy->wifi_connecting);
        command("OLED_RESTART " + id);
        expectGateway(copy->gateway_starting);
        expectNoHotspotKey();
        delay(kOledRestartTimeoutMs);
        pollOledStatus();
        expectGateway(copy->no_response, copy->disconnect_action);
        command(oled_operating_wide);
        command(query + defaults);
        radio.sf_results = {kChipFailure, -42};
        command(query + changed);
        loop();
        expectRadioUnavailable(*copy);
        command(query + defaults);
        loop();
        expectOperating("255.255.255.255");
    }
}

void testOledLocalePersistence() {
    setup();
    expectBoot("Iniciando la radio LoRa");
    command("OLED_LOCALE es");
    assert(test_locale_writes == 0);
    command(oled_operating);
    const auto status_at = millis();
    delay(19999);
    command("OLED_LOCALE en");
    expectOled({"Nodes", "online", "3 of 5", "192.0.2.10"}, oled_brand::kT1Compact, true);
    assert(test_stored_locale == "en" && test_locale_writes == 1);
    const auto frames = display.frames.size();
    for (const char* invalid : {"OLED_LOCALE EN", "OLED_LOCALE fr", "OLED_LOCALE en extra", "OLED_LOCALE", "OLED_LOCALE\ten"}) {
        command(invalid);
        assert(display.frames.size() == frames && test_locale_writes == 1);
    }
    command("OLED_LOCALE en");
    assert(display.frames.size() == frames && test_locale_writes == 1);
    assert(g_oled_status_at == status_at);
    delay(1);
    pollOledStatus();
    expectGateway("Not responding", "Open the web interface");
    setup();
    expectBoot("Starting LoRa radio");

    test_commit_fails = true;
    test_stored_delay = 7;
    assert(command("OLED_LOCALE oc-aranes").find("oled.locale_save_failed") != std::string::npos);
    expectBoot("Iniciant era ràdio LoRa");
    assert(test_stored_locale == "en" && test_locale_writes == 2);
    command("OLED_LOCALE oc-aranes");
    assert(test_locale_writes == 2);
    test_commit_fails = false;
    delay(60000);
    command("OLED_LOCALE oc-aranes");
    assert(test_stored_locale == "oc-aranes" && test_locale_writes == 3);
    setup();
    expectBoot("Iniciant era ràdio LoRa");
    assert(test_stored_delay == 7);
    for (const char* invalid : {"fr", "oc-unsupported-and-too-long-for-nvs-buffer"}) {
        test_stored_locale = invalid;
        setup();
        expectBoot("Iniciando la radio LoRa");
    }
}

void testGatewayLocale() {
    setup();
    String tag, locale, status;
    size_t updates = 0;
    while (std::getline(std::cin, tag)) {
        assert(std::getline(std::cin, locale) && std::getline(std::cin, status));
        const auto* expected = oled_locale::find(tag.c_str());
        assert(expected);
        const String payload = locale + "\n" + status + "\n";
        Serial.incoming.insert(Serial.incoming.end(), payload.begin(), payload.end());
        loop();
        loop();
        assert(Serial.incoming.empty() && g_oled_locale == expected);
        expectOperating("192.0.2.10");
        setup();
        assert(g_oled_locale == expected);
        expectBoot(expected->starting);
        ++updates;
    }
    assert(updates == std::size(oled_locale::kMessages) + 1);
}

// Se usan los datos de las trece vistas de referencia a resolución nativa.
void writeOledFrames() {
    std::strcpy(g_hotspot_ssid, "ML-123ABC");
    std::strcpy(g_hotspot_address, "https://10.42.0.1");
    std::strcpy(g_hotspot_password, "XXXX-XXXX-XXXXX");
    std::strcpy(g_oled_setup_code, "12345678");
    for (const auto& language : oled_locale::kMessages) {
        g_oled_locale = &language;
        std::strcpy(g_oled_address, "https://192.168.10.24");
        const auto emit = [&](const char* name, OledState state) {
            display.clear();
            renderOled(state, language);
            display.display();
            const auto pixels = renderPixels(display.frames.back());
            std::cout << language.tag << ' ' << name << ' ';
            for (const auto pixel : pixels) std::cout << (pixel ? '1' : '0');
            std::cout << '\n';
        };
        emit("startup", OledState::starting);
        emit("setup", OledState::setup);
        emit("installing", OledState::installing);
        g_oled_node_count = {10, 12, true};
        emit("operating", OledState::operating);
        g_oled_node_count = {0, 12, true};
        emit("offline_nodes", OledState::operating);
        g_oled_node_count = {};
        emit("missing_count", OledState::operating);
        g_oled_node_count = {254, 254, true};
        emit("full_network", OledState::operating);
        g_oled_address[0] = '\0';
        emit("no_network", OledState::operating);
        std::strcpy(g_oled_address, "https://192.168.10.24");
        emit("disconnected", OledState::disconnected);
        emit("radio_unavailable", OledState::radio_unavailable);
        emit("hotspot", OledState::hotspot);
        emit("wifi_connecting", OledState::wifi_connecting);
        emit("restarting", OledState::restarting);
    }
}

int main(int argc, const char** argv) {
    assert(argc == 2);
    const std::string test = argv[1];
    if (test == "commands") testCommands();
    else if (test == "irq") testIrq();
    else if (test == "irq-during-usb") testIrqDuringUsbDump();
    else if (test == "recovery") testRecovery();
    else if (test == "profiles") testProfiles();
    else if (test == "initialization") testInitialization();
    else if (test == "startup-delay") testStartupDelay();
    else if (test == "oled-startup-operating") testOledStartupAndOperating();
    else if (test == "oled-hotspot") testOledHotspot();
    else if (test == "oled-wifi-connecting") testOledWifiConnecting();
    else if (test == "oled-restart") testOledRestart();
    else if (test == "oled-radio-init-failure") testOledRadioInitFailure();
    else if (test == "oled-radio-recovery") testOledRadioRecovery();
    else if (test == "oled-catalogs") testOledCatalogs();
    else if (test == "oled-frames") writeOledFrames();
    else if (test == "oled-locale-persistence") testOledLocalePersistence();
    else if (test == "gateway-locale") testGatewayLocale();
    else return 1;
}
