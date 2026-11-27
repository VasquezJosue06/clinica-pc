# Clínica del PC

Prototipo académico para Ingeniería de Software TI3043, desarrollado con **Flask 3.1.3, SQLite y Python 3.12**. Implementa los nueve pasos del Informe EV3, desde la inscripción mediante un enlace que simula el QR hasta el cierre con comprobante y encuesta opcional.

Recepción valida el RUT y selecciona el equipo. El técnico registra verificaciones, checklist y observaciones. El propietario consulta el estado o el comprobante final con su RUT y código. Supervisión y administración gestionan pautas y excepciones. Auditoría consulta el historial y la bitácora. [Manual de identidad visual de INACAP](https://portales.inacap.cl/Assets/uploads/files/INACAP-MANUAL-RRSS-JV.pdf)

## Instalación y ejecución local

### Antes de empezar

- **Python 3.12** para reproducir el entorno de evaluación. Flask y los datos de zona horaria se instalan desde `requirements.txt`. SQLite viene incluido con Python estándar.
- **Una carpeta local con permisos de escritura**, por ejemplo Documentos. La instalación crea `.venv/` y la aplicación guarda la base y la clave de sesión en `instance/`.
- **Internet para obtener el código e instalar dependencias**. Una vez preparado el entorno, la demostración funciona sin conexión.
- **Un navegador** para abrir la aplicación en el mismo equipo donde corre Flask. La demostración local funciona sin instalar Docker, sin contratar hosting y sin ejecutar un servidor de base de datos separado.

### Obtener el proyecto

Si ya tiene la carpeta `clinica-pc`, ábrala en una terminal y pase al paso siguiente. Para clonar necesita [Git](https://git-scm.com/downloads) y acceso al repositorio privado.

```bash
git clone https://github.com/VasquezJosue06/clinica-pc.git
cd clinica-pc
```

Con acceso a GitHub también puede elegir **Code → Download ZIP**, extraerlo y abrir la carpeta que contiene `app.py` y `requirements.txt`.

### Linux o macOS

```bash
python3.12 --version
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m flask --app app init-db
.venv/bin/python -m flask --app app seed-demo
.venv/bin/python -m flask --app app run --host 127.0.0.1 --port 8000
```

### Windows con PowerShell

```powershell
py -3.12 --version
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app init-db
.\.venv\Scripts\python.exe -m flask --app app seed-demo
.\.venv\Scripts\python.exe -m flask --app app run --host 127.0.0.1 --port 8000
```

Las rutas anteriores ejecutan el Python del entorno virtual directamente, sin activar scripts de PowerShell. Si `py` no existe pero `python --version` muestra 3.12, use `python` en lugar de `py -3.12`.

### Abrir y usar la aplicación

Abra [Clínica del PC](http://127.0.0.1:8000/) e ingrese con una de las cuentas de la tabla de demostración. Si prefiere una base sin fichas de ejemplo, después de `init-db` use `add-user` para crear una cuenta administradora e `import-users docs/cuentas-demo.csv` para cargar el resto del personal. La contraseña de una cuenta creada manualmente requiere al menos 12 caracteres.

Los comandos de creación e importación se ejecutan **una vez para cada base nueva**. Para volver a abrir el proyecto, ejecute solo el último comando de su sistema. Use `Ctrl+C` para detener el servidor. La base queda en `instance/clinica.sqlite3`.

### Si algo falta o aparece un error

| Síntoma | Solución |
| --- | --- |
| Python 3.12 falta o tiene otra versión | Instale [Python 3.12](https://www.python.org/downloads/) o [uv](https://docs.astral.sh/uv/getting-started/installation/). Con uv ejecute `uv venv --python 3.12 .venv` para obtener la versión adecuada. Si la carpeta `.venv` se creó con otro Python, renómbrela antes de recrearla. |
| Faltan `venv` o `pip` | Con uv, cree el entorno con el comando anterior. En Linux o macOS instale con `uv pip install --python .venv/bin/python -r requirements.txt`. En Windows use `uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt`. Continúe con `init-db` en el bloque de su sistema. |
| `No module named flask` o `ZoneInfoNotFoundError` | Use el ejecutable de `.venv` y vuelva a instalar `requirements.txt`. Incluye `tzdata` para equipos sin datos de zona horaria. |
| GitHub devuelve `Repository not found` | Inicie sesión con la cuenta habilitada para el repositorio privado. Si ya tiene el código local, puede omitir la clonación. |
| No se encuentra `app.py` o `requirements.txt` | Abra la terminal en la carpeta extraída o clonada que contiene esos archivos. |
| No tiene Git | Con acceso al repositorio, descargue y extraiga el ZIP de GitHub. Si ya dispone del código local, puede empezar directamente en el paso del entorno virtual. |
| `Permission denied` o `Access is denied` al crear archivos | Mueva o extraiga el proyecto en una carpeta personal con permiso de escritura. Si el equipo del laboratorio bloquea la instalación de Python, uv o paquetes, solicite a TI un entorno autorizado. |
| Sin Internet durante la instalación | Prepare el entorno en el equipo de demostración mientras tenga conexión. Después puede iniciar Flask y usar la base local sin Internet. |
| SQLite indica que faltan tablas | Ejecute el comando `init-db` del bloque de su sistema y vuelva a iniciar el servidor. |
| El navegador indica que no puede conectarse | Compruebe que el último comando del bloque de instalación sigue ejecutándose y abra la dirección que muestra Flask. |
| No puede entrar al panel o el menú está incompleto | Use **Acceso del equipo** con una cuenta creada o importada, y revise el rol mostrado en el panel. Cada cuenta ve las opciones que permiten sus permisos. Si aún no creó las cuentas de demostración, use los comandos de la primera instalación. |
| El puerto 8000 está ocupado | Use `--port 8001` en el comando de inicio y abra [http://127.0.0.1:8001/](http://127.0.0.1:8001/). |

La instalación se comprobó desde una copia limpia en Linux con Python 3.12. El flujo [Compatibilidad](.github/workflows/compatibilidad.yml) ejecuta las pruebas en Linux, Windows y macOS. Consulte el [resultado de cada sistema](https://github.com/VasquezJosue06/clinica-pc/actions/workflows/compatibilidad.yml). Para reproducir la demo, use una carpeta local escribible en un volumen que admita enlaces duros, como NTFS, APFS o ext4. [Entornos virtuales de Python](https://docs.python.org/3.12/library/venv.html)

## Guía de uso del sitio

Con Flask iniciado, abra [Clínica del PC](http://127.0.0.1:8000/). La inscripción está en el inicio. El personal usa **Acceso del equipo** con una cuenta individual. Para probar con otra cuenta, presione **Salir** y vuelva a entrar. En **Mi cuenta** puede cambiar su contraseña.

### Credenciales de la demostración local

Abra **Acceso del equipo** después de ejecutar `init-db` y `seed-demo`.

| Rol | Usuario | Contraseña de demostración |
| --- | --- | --- |
| Administración | `administracion.demo` | `DemoAdmin123` |
| Recepción | `recepcion.demo` | `DemoRecepcion123` |
| Técnico | `tecnico.demo` | `DemoTecnico123` |
| Técnico | `tecnico2.demo` | `DemoTecnico124` |
| Técnico | `tecnico3.demo` | `DemoTecnico125` |
| Técnico | `tecnico4.demo` | `DemoTecnico126` |
| Técnico | `tecnico5.demo` | `DemoTecnico127` |
| Supervisión | `supervisor.demo` | `DemoSupervisor123` |
| Auditoría | `auditor.demo` | `DemoAuditor123` |

Por defecto, `seed-demo` conserva las contraseñas existentes y crea las cuentas que faltan. Si la base ya fue preparada con `seed-demo`, ejecute `flask --app app seed-demo --reset-passwords` en el entorno virtual para aplicar las claves de la tabla sin reiniciar las fichas. Las bases preparadas con este comando aceptan inicio de sesión desde el mismo equipo. Use estas claves únicamente para prácticas con datos ficticios.

### Quince equipos de demostración ya recibidos

El comando `seed-demo` carga **quince recepciones ficticias**, con folios `PC-DEMO-01` a `PC-DEMO-15`. Incluye equipos Lenovo, HP, Acer, Dell, ASUS y Samsung, además de un equipo sin identificar que no enciende. En una base nueva se asignan tres fichas a cada técnico. Los folios `PC-DEMO-01`, `PC-DEMO-11` y `PC-DEMO-13` corresponden al mismo propietario, y los folios `PC-DEMO-02` y `PC-DEMO-12` comparten otro RUT.

Puede repetir el comando. Las fichas existentes conservan su folio, estado, observaciones y asignación. Para probar también la inscripción y la recepción manual, use el recorrido siguiente con un equipo distinto.

En Linux, ejecute `.venv/bin/python -m flask --app app seed-demo` para ampliar una base de demostración existente. Ingrese con cualquiera de las cuentas técnicas y abra **Fichas** para ver los equipos que tiene asignados.

### Propietario e inscripción

1. Seleccione **Inscribir mi equipo**. El enlace simula la entrada por QR.
2. Complete el formulario con un nombre ficticio, el RUT de demostración `12.345.678-5` y los datos del equipo. Puede usar un notebook de marca `Demo`, modelo `Equipo` y serie `SIM-01`. Elija un canal de contacto simulado y complete el campo correspondiente, por ejemplo `prueba@example.com` para correo.
3. Si desea, declare qué accesorios espera entregar. Acepte el aviso de tratamiento y marque el canal elegido. Si desea probar la encuesta al final, habilítela antes de confirmar.
4. Presione **Confirmar inscripción** y conserve el comprobante, que incluye la referencia de preinscripción y el código de consulta. Para demostrar la selección entre equipos, repita con el mismo RUT y una serie distinta, como `SIM-02`.
5. Desde el menú **Consultar mi equipo**, ingrese el RUT y el código del comprobante. Cada inscripción tiene su propio código. La consulta muestra el estado de la ficha y, cuando se cierra la atención, el comprobante final.

**Si el equipo no enciende o faltan datos**, elija el estado de encendido y describa el problema si puede. Deje en blanco marca, modelo o serie si los desconoce. Para el tipo de equipo puede seleccionar **Por identificar**. Aunque dos equipos del mismo propietario carezcan de serie, cada inscripción recibe una referencia `PRE-…` distinta. Presente la referencia junto con el equipo.

### Recepción y asignación

1. Ingrese como `recepcion.demo`. En **Recepción**, escriba el RUT y presione **Buscar inscripciones**.
2. Busque el equipo por su serie y abra su preinscripción. Confirme tipo, marca, modelo y serie. Seleccione la actividad y asigne a `tecnico.demo`.
3. Registre los accesorios que realmente recibió. Si el propietario declaró accesorios, verá esa información por separado. Si todavía no puede determinar el diagnóstico o el trabajo, deje esos campos en blanco y el sistema los marcará como pendientes. Presione **Admitir equipo y emitir ficha**.
4. Si falta la serie, verifíquela en una etiqueta u otra fuente disponible. Si sigue sin identificarse, deje la serie en blanco y use el folio `PC-…` para asociar el equipo con su ficha. **Historial** admite búsquedas por ese folio.

### Atención técnica y cierre

1. Ingrese como `tecnico.demo`, abra **Fichas** y seleccione el folio asignado. **Flujo de atención** indica el paso activo. Use **Ir al paso actual** para abrir el formulario correspondiente. Si más tarde encuentra una serie faltante y la ficha sigue abierta, use **Registrar serie**.
2. Registre la **verificación inicial**. Si la realizó junto al propietario, marque la casilla opcional. El **checklist** usa la última versión del año vigente para el servicio o la pauta más reciente de un año anterior. Al guardarlo, la ficha conserva la versión aplicada.
3. Agregue las **observaciones** necesarias y continúe. Si una observación se marcó como bloqueante, documente su solución con **Registrar resolución** antes de cerrar.
4. Complete la **verificación posterior** con las mismas categorías de funcionamiento. Registre el **contacto** por un canal autorizado. Si elige **Sin respuesta**, la ficha permanece en ese paso. El prototipo registra el resultado del contacto realizado fuera del sitio.
5. Registre la **prueba conjunta** y quién retira el equipo. Para probar un retiro por tercero, incluya un teléfono ficticio y autorice ese canal al inscribir el equipo. En la prueba conjunta abra **Datos para retiro por tercero** y registre la referencia de la autorización previa por teléfono o WhatsApp.
6. Seleccione el estado final y presione **Cerrar atención**. Abra **Ver comprobante final** para consultarlo o imprimirlo. Si se autorizó la encuesta al inscribir el equipo, el comprobante ofrece un enlace de un solo uso para calificar la atención del 1 al 7.

### Supervisión, administración y auditoría

| Cuenta de demostración | Qué hacer en el sitio |
| --- | --- |
| `supervisor.demo` | Abra **Configuración** para definir el límite de recepción o publicar una pauta. En la ficha, abra **Supervisar ficha** para reasignar el técnico o anular con motivo. |
| `administracion.demo` | Abra **Configuración** para crear, desactivar o reactivar cuentas. Use **Roles** para configurar y asignar permisos. |
| `auditor.demo` | Abra **Historial** para ver todas las fichas y filtrar por serie o folio. En **Auditoría** puede consultar los movimientos registrados. |

Las opciones descritas corresponden a los permisos iniciales. Si se personaliza un rol, el menú y las operaciones disponibles se ajustan a sus permisos.

### Publicar y descargar pautas técnicas

En **Configuración**, seleccione el servicio, indique el año y escriba un ítem por línea o adjunte un PDF con texto seleccionable, un Word `.docx` o un Excel `.xlsx` de hasta 2 MB. Para Excel, use una columna con encabezado **Ítem**. La carpeta [pautas](pautas/) contiene un archivo de prueba para cada formato. Pulse **Publicar nueva versión**. Haga clic en cualquier pauta publicada para descargar su PDF con la identidad visual de INACAP.

El formulario admite hasta 24 ítems de 140 caracteres. Una versión con un año futuro queda publicada para ese año. Los checklists pendientes toman la pauta vigente al abrirlos, y los guardados conservan la versión aplicada.

## Crear, editar y asignar roles

1. Inicie sesión con una cuenta que tenga **Administrar roles, permisos y cuentas**. La cuenta inicial de Administración ya tiene ese permiso.
2. Abra **Roles** y elija un código único, por ejemplo `taller_tarde`, además de un nombre visible. Marque los permisos de la función y guarde. Para un equipo técnico, elija **Consultar fichas asignadas** y **Trabajar en fichas propias y cerrar atenciones**. Añada **Emitir comprobantes** si debe entregarlos.
3. Use **Asignar rol** para una cuenta activa. Al crear cuentas en **Configuración**, el rol nuevo aparece en la lista. Para importar cuentas por CSV, use su código en la columna `role`.
4. Para ajustar un rol, ábralo en **Roles registrados**, modifique sus permisos y guarde. El servidor aplica el cambio en la siguiente solicitud, incluso para sesiones abiertas.

Cada cuenta tiene un rol. Los cinco perfiles iniciales son configuraciones editables. Los roles y sus permisos se almacenan en SQLite. El catálogo contiene las operaciones que la aplicación sabe controlar, por lo que se pueden crear todas las combinaciones válidas desde la interfaz. La administración de roles y cuentas está reservada a un mismo permiso porque asignar una cuenta a un rol privilegiado también concede sus accesos.

El sistema conserva al menos una cuenta activa habilitada para administrar accesos. Antes de quitar permisos de trabajo a una cuenta con fichas abiertas, reasigne esas fichas. Los cambios de rol y permisos quedan en la bitácora. El diseño usa control de acceso basado en roles y comprueba permisos en el servidor en cada solicitud. [NIST RBAC](https://csrc.nist.gov/glossary/term/role_based_access_control) · [Guía de autorización OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)

### Actualizar una base existente

Detenga el servidor y, con el entorno virtual activo, ejecute lo siguiente una vez:

```bash
python -m flask --app app backup backups/antes-de-roles.sqlite3
python -m flask --app app init-db
python -m flask --app app run --host 127.0.0.1 --port 8000
```

Si el nombre de respaldo ya existe, elija uno nuevo. La migración conserva las cuentas, sus identificadores, las fichas y la bitácora. Ejecutar `init-db` de nuevo conserva también los roles personalizados y sus permisos.

## Verificación y respaldo

```bash
python -m unittest discover -s tests -v
python -m tools.verify_pilot
python -m flask --app app backup backups/ensayo.sqlite3
```

El ensayo de 45 sesiones usa HTTP local y crea una base SQLite temporal con datos ficticios. Puede ejecutarse con el servidor de la demostración activo. Consulte el [registro de pruebas](docs/resultado-de-pruebas.txt) y las [métricas del piloto](docs/resultado-piloto.json).

Al actualizar una base existente, ejecute `init-db` después del respaldo para incorporar las columnas de preinscripción y la versión de sesión de las cuentas. Tras esta actualización, vuelva a iniciar sesión.

El respaldo usa la API de copias de SQLite y comprueba la integridad antes de publicarlo en la ruta indicada. Para un ensayo de restauración, mantenga la base original y ejecute las comprobaciones sobre una copia separada. Las rutas `instance/` y `backups/` están excluidas de Git.

La clave de sesión local se genera en `instance/session.key` con permisos restrictivos. También se admite `CLINICA_SECRET_KEY` desde el entorno. La demostración usa SQLite y se limita a loopback: es reproducible sin servicios externos. El servidor de desarrollo sirve para la evaluación local. La operación con público requiere confirmar el entorno institucional, TLS, autorización y conservación, cifrado del volumen y de las copias, y medir disponibilidad y rendimiento con la carga prevista.

## Correspondencia con el Informe EV3

| Sección del informe | Evidencia en el repositorio |
| --- | --- |
| E. Diseño, flujo y aceptación | [Aplicación y transiciones](app.py) · [Modelo persistente](schema.sql) · [Prueba de atención completa](tests/test_workflow.py#L71) |
| F. Sistemas críticos y seguridad | [Matriz de controles y referencias ISO/OWASP](docs/evaluacion.md#sistemas-críticos-y-comprobaciones) · [Prueba de límites y recuperación](tests/test_workflow.py#L162) |
| Correspondencia con la escala de apreciación | [Trazabilidad RF–HU–CU](docs/evaluacion.md#flujo-y-casos-de-uso) · [Resultados de instalación y pruebas](docs/resultado-de-pruebas.txt) |

El [Informe EV3 actualizado](docs/Informe-EV3-TI3043-Clinica-PC.docx) conserva la comparación de despliegue como análisis de alternativas para una operación futura.
