# Clínica del PC

Proyecto académico de Ingeniería de Software TI3043 de Josue Vasquez Jara. Los tres prototipos recorren una atención desde la inscripción del equipo hasta el cierre y el comprobante. Use datos ficticios en la demostración.

| Prototipo | Cómo se ejecuta | Dónde guarda las fichas |
| --- | --- | --- |
| **1. EV3 con Flask** | Aplicación original en la raíz, con Python y Flask. [Instrucciones EV3](docs/EV3.md) | SQLite local de EV3 |
| **2. EV4 con servidor** | Aplicación EV4 con sesiones y fichas compartidas. [Instrucciones EV4 con servidor](prototipos/ev4-servidor/) | SQLite de la instancia EV4 |
| **3. EV4 autónomo** | Abra el archivo HTML en el navegador. [Instrucciones EV4 autónomo](prototipos/ev4-autonomo/) | Almacenamiento local del navegador |

## Descargar

Desde GitHub, seleccione **Code → Download ZIP** y extraiga la carpeta completa. También puede clonar el repositorio.

```bash
git clone https://github.com/VasquezJosue06/clinica-pc.git
cd clinica-pc
```

## Material de la entrega

- [Informe EV3](docs/Informe-EV3-TI3043-Clinica-PC.docx) y [guía de estudio EV3](para%20la%20ev3/Guia%20de%20estudio%20y%20defensa%20EV3%20-%20Clinica%20del%20PC.pdf).
- [Informe EV4](docs/ev4/Informe-EV4-TI3043-Clinica-PC.docx), [presentación EV4](docs/ev4/Presentacion-oral-EV4-Josue-Vasquez-Jara.pptx) y [guion de 10 minutos](docs/ev4/Guion-EV4.txt).
- [UML v1.3, trazabilidad y pruebas](docs/ev4/).

El servidor y el túnel de la exposición quedaron apagados. El repositorio entrega los archivos y las instrucciones para ejecutarlos. Las bases de datos, sesiones y configuraciones de la máquina anfitriona se crean en cada instalación.
