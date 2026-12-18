# Verificación desde una descarga pública

**18 de diciembre de 2026.** Se descargó el ZIP de la rama `main` por HTTPS sin sesión de GitHub. La revisión probada fue [2854456](https://github.com/VasquezJosue06/clinica-pc/tree/2854456d3fcfe83cc6dd09fe01fc60ae0e0c5e94). Se instaló desde una carpeta limpia con Python 3.12.16. Las pruebas de navegador usaron Brave y los documentos se abrieron con LibreOffice. Se usaron bases y perfiles temporales con datos ficticios.

| Prototipo | Resultado | Evidencia |
| --- | --- | --- |
| EV3 Flask | Inicio y acceso HTTP 200. 11 pruebas aprobadas. El piloto ejecutó 45 sesiones en tres rondas, 405 solicitudes y 54 inscripciones. En la prueba de recuperación se abrió la copia y se verificaron su integridad y el historial. | [Suite](ev3-suite.txt) · [Piloto JSON](ev3-piloto.json) |
| EV4 servidor | 12 pruebas aprobadas. Recorrido desde inscripción hasta cierre Operativo, comprobante y encuesta persistente. Se verificaron cupo, versión por ficha, bloqueos, permisos y rechazo de un código incorrecto. Otra sesión vio el cupo, la pauta, el rol y la cuenta sin recargar. | [Suite](ev4-suite.txt) · [Recorrido](ev4-servidor-recorrido.txt) · [Sincronización](ev4-servidor-sincronizacion.txt) |
| EV4 autónomo | Recorrido completo desde `file://` con la red deshabilitada. Se comprobó la persistencia de la encuesta, la creación de cuenta y rol, el tope y la pauta vigente en el navegador. Cero solicitudes HTTP/HTTPS. | [Recorrido](ev4-autonomo-recorrido.txt) · [Roles y configuración](ev4-autonomo-roles.txt) |

Los dos ejemplares EV3 del informe abrieron en 25 páginas cada uno. El informe EV4 abrió en 17 páginas y la PPT abrió con 11 diapositivas. Se comprobaron los destinos locales de ocho enlaces del informe EV4 y siete de la PPT en la copia descargada.

El correo fue simulado y el modo QR de red local se comprobó en el mismo PC. El servidor de la presentación, Tailscale y su inicio automático quedaron apagados. Los tiempos del piloto describen este entorno y la aceptación formal permanece pendiente.

Tras reorganizar el repositorio, se copió cada carpeta de prototipo a una ubicación separada. EV3 volvió a pasar sus 11 pruebas. EV4 servidor instaló sus propias dependencias, pasó 12 pruebas y arrancó con siete cuentas de muestra. El HTML independiente abrió sin red y permitió comprobar la gestión de roles, el cupo y las pautas sin acceder a las otras carpetas.

Consulte también la [reprueba del ZIP reorganizado, con cada carpeta ejecutada por separado](carpetas-independientes.md).
