# EV4 con servidor

Esta versión usa Python 3.12 y SQLite. Las fichas se comparten entre los navegadores conectados a la misma instancia.

## Preparar la demo

Ejecute los comandos desde la raíz del repositorio. Internet se usa para descargar las dependencias. Después de instalarlas, el flujo local funciona sin conexión.

**Linux o macOS**

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python prototipos/ev4-servidor/ev4_server.py --port 34399 --demo-local instance/ev4-servidor
```

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe prototipos\ev4-servidor\ev4_server.py --port 34399 --demo-local instance\ev4-servidor
```

Abra [la demo local](http://127.0.0.1:34399/#inscripcion). Desde **Acceso del equipo**, abra **Ver cuentas de demostración** para elegir una de las siete cuentas ficticias. Use perfiles de navegador distintos si quiere abrir varias sesiones en el mismo PC. `Ctrl+C` detiene el servidor. La carpeta `instance/ev4-servidor` conserva las fichas y cuentas de esa instalación.

## Recorrido y permisos

- **Propietario** inscribe y consulta con RUT y código. Tras el cierre puede ver el comprobante y responder la encuesta.
- **Recepción** busca por RUT, consulta el cupo disponible, confirma y deriva.
- **Técnico** trabaja con sus fichas asignadas y la pauta que quedó aplicada.
- **Supervisor** consulta las inscripciones y supervisa y reasigna fichas. En **Tope y pautas** configura el cupo y publica versiones por servicio y año.
- **Administración** gestiona cuentas y roles y puede configurar el tope y las pautas.
- **Auditoría** consulta los eventos de las atenciones.

El tope `0` deja la recepción sin límite. Una inscripción que excede el tope sigue pendiente. Una ficha que ya entró a Checklist conserva su pauta cuando se publica otra.

## Inscripción desde otro equipo

En una red local de confianza, agregue `--lan-host IP_DEL_PC` al comando de inicio y sustituya `IP_DEL_PC` por la IPv4 del anfitrión. En el PC, abra [Inicio](http://127.0.0.1:34399/#inicio) y despliegue **Inscribir desde un celular** para mostrar el QR generado para esa red. El formulario se abre desde la LAN. El equipo de atención sigue usando el acceso local en el anfitrión.

La versión de la exposición usó un dominio HTTPS del anfitrión y una base ficticia separada. Ese servicio se apagó al terminar. Si ya se dispone de un proxy HTTPS propio que entregue las solicitudes al servidor en loopback y conserve el encabezado de host, esta edición conserva las opciones `--private-origin` y `--shared-demo` para reproducir esa modalidad con un dominio y una carpeta propios. Use únicamente datos ficticios, ya que el selector de demostración permite acceder a las cuentas de prueba.

## Pruebas

Desde esta carpeta, con las dependencias instaladas, ejecute `python -m unittest discover -s tests -v`. La aplicación usa el HTML hermano de [EV4 autónomo](../ev4-autonomo/). Mantenga ambas carpetas en sus ubicaciones al copiar el proyecto.
