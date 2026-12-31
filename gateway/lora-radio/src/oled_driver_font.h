#pragma once

// La biblioteca inicializa el puntero antes de la primera llamada a setFont.
// Se sustituye también su valor de arranque, sin enlazar las fuentes incluidas.
#ifdef __cplusplus
#define OLEDDISPLAYFONTS_h
extern const unsigned char Fixed_6x10[];
#define ArialMT_Plain_10 Fixed_6x10
#endif
