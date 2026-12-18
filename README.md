# Clínica del PC

Proyecto académico de Ingeniería de Software TI3043 de Josue Vasquez Jara. Los tres prototipos recorren una atención desde la inscripción del equipo hasta el cierre y el comprobante. Use datos ficticios.

## Prototipos

| Evaluación | Carpeta del prototipo | Instrucciones y requisitos |
| --- | --- | --- |
| EV3 | [Prototipo Flask](EV3/prototipo-flask/) | [INSTRUCCIONES.txt](EV3/prototipo-flask/INSTRUCCIONES.txt) · [Guía ampliada](EV3/prototipo-flask/docs/EV3.md) |
| EV4 | [Prototipo con servidor](EV4/prototipo-servidor/) | [INSTRUCCIONES.txt](EV4/prototipo-servidor/INSTRUCCIONES.txt) · [Guía ampliada](EV4/prototipo-servidor/README.md) |
| EV4 | [Prototipo autónomo](EV4/prototipo-autonomo/) | [INSTRUCCIONES.txt](EV4/prototipo-autonomo/INSTRUCCIONES.txt) · [Guía ampliada](EV4/prototipo-autonomo/README.md) |

Seleccione **Code → Download ZIP** y extraiga el repositorio. Cada carpeta de prototipo incluye los archivos necesarios para ejecutarla. EV3 y EV4 con servidor necesitan Python 3.12 y la instalación inicial de sus dependencias. EV4 autónomo abre directamente en un navegador y conserva las fichas en ese perfil.

## Material de la entrega

- **EV3.** [Informe](EV3/Informe-EV3-TI3043-Clinica-PC.docx), [informe base del prototipo](EV3/prototipo-flask/docs/Informe-EV3-TI3043-Clinica-PC.docx) y [guía de estudio](EV3/Guia%20de%20estudio%20y%20defensa%20EV3%20-%20Clinica%20del%20PC.pdf).
- **EV4.** [Informe](EV4/documentacion/Informe-EV4-TI3043-Clinica-PC.docx), [PPT](EV4/documentacion/Presentacion-oral-EV4-Josue-Vasquez-Jara.pptx), [guion de diez minutos](EV4/documentacion/Guion-EV4.txt) y [UML, trazabilidad y evidencias](EV4/documentacion/).

## Pruebas con una descarga sin iniciar sesión

| Variante | Resultado de la prueba |
| --- | --- |
| **EV3 Flask** | 11 pruebas aprobadas. Piloto de 45 sesiones en tres rondas, con 405 solicitudes, 54 inscripciones y restauración comprobada. |
| **EV4 servidor** | 12 pruebas aprobadas y recorrido hasta cierre, comprobante y encuesta. El cupo, la pauta, el rol y la cuenta se hicieron visibles en otros perfiles sin recargar. |
| **EV4 autónomo** | Recorrido completo con la red deshabilitada, comprobante y encuesta persistente, roles y configuración. Cero solicitudes HTTP/HTTPS. |

Los informes y la PPT se abrieron en LibreOffice desde la copia descargada. Consulte el [registro de prueba, sus límites y archivos de evidencia](pruebas-descarga-publica/).

La demo de la presentación, el túnel de Tailscale y su arranque automático permanecen apagados. Las bases de cada instalación se crean al ejecutar el prototipo.
