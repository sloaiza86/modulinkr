#pragma once

#include <cstring>

namespace oled_locale {

struct Lines {
    const char* first;
    const char* second;
};

struct Messages {
    const char* tag;
    const char* starting;
    const char* no_network;
    const char* check_network;
    const char* join_setup_network;
    const char* password;
    const char* retry_wifi;
    const char* gateway_starting;
    const char* no_response;
    const char* disconnect_action;
    const char* wifi_connecting;
    Lines radio_unavailable;
    const char* setup_code;
    const char* configure_gateway;
    const char* continue_setup;
    Lines online_nodes;
    const char* no_data;
    const char* node_count;
};

inline constexpr Messages kMessages[] = {
    {"es", "Iniciando la radio LoRa", "Sin conexión", "Comprueba la conexión de red",
     "Conéctate a la red Wi-Fi", "Contraseña", "PRG: reintentar Wi-Fi", "Reiniciando el Gateway", "Sin respuesta",
     "Abre el visor web", "Conectando a\nla red Wi-Fi", {"Radio LoRa", "No disponible"}, "Código de acceso",
     "Configura el Gateway", "Continúa en el navegador", {"Nodos", "en línea"}, "Sin datos", "%u de %u"},
    {"en", "Starting LoRa radio", "No connection", "Check the network",
     "Connect to Wi-Fi", "Password", "PRG: retry Wi-Fi", "Restarting the Gateway", "Not responding",
     "Open the web interface", "Connecting to Wi-Fi", {"LoRa radio", "Unavailable"}, "Setup code",
     "Set up the Gateway", "Continue in your browser", {"Nodes", "online"}, "No data", "%u of %u"},
    {"ca", "Iniciant la ràdio LoRa", "Sense connexió", "Comprova la connexió",
     "Connecta't a la Wi-Fi", "Contrasenya", "PRG: torna-ho a provar", "Reiniciant el Gateway", "No respon",
     "Obre la interfície web", "Connectant a la Wi-Fi", {"Ràdio LoRa", "No disponible"}, "Codi d'accés",
     "Configura el Gateway", "Continua al navegador", {"Nodes", "en línia"}, "Sense dades", "%u de %u"},
    {"ca-valencia", "Iniciant la ràdio LoRa", "Sense connexió", "Comprova la connexió",
     "Connecta't a la Wi-Fi", "Contrasenya", "PRG: torna-ho a provar", "Reiniciant el Gateway", "No respon",
     "Obri la interfície web", "Connectant a la Wi-Fi", {"Ràdio LoRa", "No disponible"}, "Codi d'accés",
     "Configura el Gateway", "Continua en el navegador", {"Nodes", "en línia"}, "Sense dades", "%u de %u"},
    {"eu", "LoRa irratia abiarazten", "Konexiorik ez", "Egiaztatu sare-konexioa",
     "Konektatu Wi-Fira", "Pasahitza", "PRG: saiatu berriro", "Gatewaya berrabiarazten", "Erantzunik ez",
     "Ireki web-interfazea", "Wi-Fi sarera konektatzen", {"LoRa irratia", "Ez dabil"}, "Sarbide-kodea",
     "Konfiguratu Gatewaya", "Jarraitu nabigatzailean", {"Lineako", "nodoak"}, "Daturik ez", "%u / %u"},
    {"gl", "Iniciando a radio LoRa", "Sen conexión", "Comproba a conexión",
     "Conéctate á Wi-Fi", "Contrasinal", "PRG: reintentar Wi-Fi", "Reiniciando o Gateway", "Non responde",
     "Abre a interface web", "Conectando á rede Wi-Fi", {"Radio LoRa", "Non dispoñible"}, "Código de acceso",
     "Configura o Gateway", "Continúa no navegador", {"Nodos", "en liña"}, "Sen datos", "%u de %u"},
    {"oc-aranes", "Iniciant era ràdio LoRa", "Sense hilat", "Verifica era connexion",
     "Connecta-te ath Wi-Fi", "Contrasenha", "PRG: torna a connectar", "Reaviant eth Gateway", "Non respon",
     "Daurís era interfícia web", "Connexion ath Wi-Fi", {"Ràdio LoRa", "Non disponible"}, "Còdi d'accès",
     "Prepara eth Gateway", "Contunha en navegador", {"Nodes", "en linha"}, "Sense donades", "%u de %u"},
};

inline constexpr char kGatewayLabel[] = "Gateway";
inline constexpr const Messages& kDefault = kMessages[0];
inline constexpr char kNamespace[] = "oled";
inline constexpr char kStorageKey[] = "locale";

inline const Messages* find(const char* tag) {
    for (const auto& messages : kMessages) {
        if (std::strcmp(tag, messages.tag) == 0) return &messages;
    }
    return nullptr;
}

}  // namespace oled_locale
