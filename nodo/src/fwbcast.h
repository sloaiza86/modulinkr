// ModuLinkr, recepción de firmware por índices (frame-format.md §20).
// Los fragmentos de 160 bytes se escriben en su posición y el mapa conserva
// los originales recibidos. Las mezclas y las rondas de reparación completan
// los huecos. Al terminar se entrega la imagen a fwota para verificarla e
// instalarla mediante una orden separada.

#pragma once

#include <cstddef>
#include <cstdint>

namespace fwbcast {

// Tamaño lógico compartido por LoRa y el adaptador celular.
constexpr size_t kFragBytes = 160;

// Topes de los parámetros que anuncia la oferta. No están fijados en el
// firmware (viajan en el FW_BCAST_OFFER) para no atar el formato a una
// decisión que puede cambiar, pero sí acotados: de ellos sale cuánta memoria
// se reserva, y una oferta con valores absurdos no puede hacer que el nodo
// intente reservar lo que no tiene.
constexpr uint16_t kMaxK = 256;
constexpr uint8_t  kMaxR = 16;

// Estado con el que se responde a una oferta.
enum class Offer : uint8_t {
    ACCEPTED = 0,   // se acepta y se empieza (o se reanuda)
    REJECTED = 1,   // versión igual o anterior a la que corre
    ERROR    = 2,   // no hay partición, no hay memoria o los parámetros no valen
};

// Prepara el módulo y reanuda si un reinicio dejó algo a medias.
void begin(const char* running_version);

// La identidad de imagen es tamaño y SHA-256. Cambiar de sesión o parámetros
// conserva originales, después de cerrar las mezclas de la sesión anterior.
Offer onOffer(uint32_t xfer, uint32_t total_len, const uint8_t sha[32],
              const char* version, uint16_t block_k, uint8_t block_r);

// Un fragmento, original o mezcla (FW_BCAST_DATA, §20.7). El índice dice cuál
// es: por debajo del número de originales es un original y va al
// desplazamiento 160·index; por encima es una mezcla.
void onData(uint32_t xfer, uint16_t index, const uint8_t* data, size_t len);

// Entrada de originales compartida con NB-IoT. Exige identidad y longitud
// exactas; un duplicado debe coincidir con los bytes realmente escritos.
bool onOriginal(const uint8_t sha[32], uint16_t index, const uint8_t* data, size_t len);

// Cierra el bloque en curso: despeja lo que pueda con las mezclas recibidas y
// guarda el mapa. Se llama sola al cambiar de bloque; existe aparte para
// poder cerrar el último antes de responder a una pregunta.
void closeBlock();

// Identificador en curso, o 0 si no hay transferencia.
uint32_t xfer();

// Originales que faltan y total, para el log y para decidir si ya está.
uint16_t missing();
uint16_t totalFrags();

// Todos los originales recibidos. Al llegar aquí la transferencia se le
// entrega a fwota, que es quien la instala.
bool complete();

// Mapa de recibidos para el FW_BCAST_MAP (§20.9). `parts` dice en cuántas
// tramas cabe; `part` copia el trozo n en el búfer y devuelve su tamaño.
uint8_t mapParts();
size_t  mapPart(uint8_t n, uint8_t* out, size_t out_max);
bool checkpointMap(size_t offset, uint8_t* out, size_t length);
bool checkpointForRestart();

// Abandona la transferencia y borra el progreso persistente.
void reset();

// Suelta la memoria de una transferencia parada, conservando lo escrito en
// flash y el mapa para poder continuar después de una pausa larga.
void expireIfIdle(uint32_t now_ms);

// ----- El generador de las mezclas (§20.3) -----
//
// Público para poder comprobarlo contra los vectores de prueba de la
// especificación sin instrumentar el módulo entero. Esa comprobación es la
// defensa contra el único fallo que aquí sería silencioso: que el gateway y el
// nodo no calculen la misma máscara.
uint32_t seed(uint32_t xfer_id, uint16_t block, uint8_t parity);
uint32_t nextRand(uint32_t x);
void     mask(uint32_t xfer_id, uint16_t block, uint8_t parity,
              uint16_t k, uint8_t* out);

}  // namespace fwbcast

namespace fwbcast { bool receiving(uint32_t now_ms); }
