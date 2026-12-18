# Clínica del PC

Proyecto académico de Ingeniería de Software TI3043 de Josue Vasquez Jara. Los tres prototipos recorren una atención desde la inscripción del equipo hasta el cierre y el comprobante. Use datos ficticios.

## Empezar

[Descargar el ZIP público](https://github.com/VasquezJosue06/clinica-pc/archive/refs/heads/main.zip). Extraiga el ZIP completo y abra el `INSTRUCCIONES.txt` de la variante que quiera probar. También puede copiar la carpeta completa de un solo prototipo y ejecutarlo desde allí.

| Prototipo | Úselo para | Requisitos y acceso |
| --- | --- | --- |
| **EV3 con Flask** | Reproducir la versión original de la evaluación. | Python 3.12. Abra `http://127.0.0.1:8000/` con Flask en ejecución. [Instrucciones](EV3/prototipo-flask/INSTRUCCIONES.txt) · [Guía EV3](EV3/prototipo-flask/docs/EV3.md) |
| **EV4 con servidor** | Probar el flujo con varias sesiones, cupos, pautas y permisos aplicados en el servidor. | Python 3.12. Abra `http://127.0.0.1:34399/#inscripcion` con el servidor en ejecución. [Instrucciones](EV4/prototipo-servidor/INSTRUCCIONES.txt) · [Guía EV4](EV4/prototipo-servidor/README.md) |
| **EV4 autónomo** | Probar la atención completa sin internet ni instalar Python. | Edge, Chrome o Brave. Abra `Clinica-PC-EV4.html` desde la carpeta del prototipo. [Instrucciones](EV4/prototipo-autonomo/INSTRUCCIONES.txt) · [Guía del HTML](EV4/prototipo-autonomo/README.md) |

Las versiones con servidor necesitan internet para instalar dependencias la primera vez. Ejecute sus comandos desde la carpeta que contiene **su propio** `requirements.txt` y mantenga abierta la terminal durante la demo. Para retomar más adelante, basta con el comando de inicio. El HTML autónomo guarda la práctica en el perfil del navegador y permite usar varias pestañas del mismo archivo.

## Material de la entrega

- **EV3.** [Informe](EV3/Informe-EV3-TI3043-Clinica-PC.docx), [informe base del prototipo](EV3/prototipo-flask/docs/Informe-EV3-TI3043-Clinica-PC.docx) y [guía de estudio](EV3/Guia%20de%20estudio%20y%20defensa%20EV3%20-%20Clinica%20del%20PC.pdf).
- **EV4.** [Informe](EV4/documentacion/Informe-EV4-TI3043-Clinica-PC.docx), [PPT](EV4/documentacion/Presentacion-oral-EV4-Josue-Vasquez-Jara.pptx), [guion de diez minutos](EV4/documentacion/Guion-EV4.txt) y [UML, trazabilidad y evidencias](EV4/documentacion/).

## Pruebas con una descarga sin iniciar sesión

| Variante | Resultado de la prueba |
| --- | --- |
| **EV3 Flask** | 11 pruebas aprobadas. Piloto de 45 sesiones en tres rondas, con 405 solicitudes, 54 inscripciones y restauración comprobada. |
| **EV4 servidor** | 12 pruebas aprobadas y recorrido hasta cierre, comprobante y encuesta. El cupo, la pauta, el rol y la cuenta se hicieron visibles en otros perfiles sin recargar. |
| **EV4 autónomo** | Recorrido completo con la red deshabilitada, comprobante y encuesta persistente, roles y configuración. Cero solicitudes HTTP/HTTPS. |

El [registro de descarga pública](pruebas-descarga-publica/) reúne los recorridos, los resultados y sus límites. La [prueba de carpetas independientes](pruebas-descarga-publica/carpetas-independientes.md) documenta la revisión del ZIP reorganizado, las instalaciones limpias y la apertura de los informes y la PPT.

La demo de la presentación, el túnel de Tailscale y su arranque automático permanecen apagados. Las bases de cada instalación se crean al ejecutar el prototipo.
