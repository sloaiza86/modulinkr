# Comunicar un problema de seguridad

Si se sospecha que un fallo puede exponer datos, alterar órdenes o permitir accesos indebidos, se utiliza la [sección de seguridad del repositorio](https://github.com/sloaiza86/modulinkr/security). Se elige **Report a vulnerability** y se envía el informe de forma privada. GitHub describe los pasos en su [guía de comunicación privada](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability).

Si el formulario privado no aparece, se solicita un canal de contacto al responsable del repositorio sin incluir los detalles técnicos del fallo. Se evita publicar información sensible en incidencias, solicitudes de incorporación, conversaciones, la Wiki o registros de compilación.

## Qué debe incluir el informe

Se indica la revisión del código o la versión del componente, el modo de instalación, la plataforma y el efecto observado. Se describe el comportamiento esperado y, si ya se dispone de ella, la evidencia mínima obtenida en un entorno autorizado y aislado.

Se excluyen contraseñas, tokens, identificadores reales, claves, copias de seguridad y datos de instalaciones en servicio. Si hubo exposición de credenciales, se indica el tipo de credencial afectada sin enviar su valor.

## Seguimiento

Se comprueba el informe en privado y se identifican las versiones y funciones afectadas. Se prepara la corrección y se contrasta el resultado antes de coordinar su divulgación. La existencia de una revisión en desarrollo no acredita su disponibilidad como actualización. Las entregas distribuidas se identifican en el [índice de versiones](https://github.com/sloaiza86/modulinkr/releases).
