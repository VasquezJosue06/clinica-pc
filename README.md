# Clínica del PC

Prototipo académico para Ingeniería de Software TI3043, desarrollado con **Flask 3.1.3, SQLite y Python 3.12**. Implementa los nueve pasos del Informe EV3, desde la inscripción mediante un enlace que simula el QR hasta el cierre con comprobante y encuesta opcional.

Recepción valida el RUT y selecciona el equipo. El técnico registra verificaciones, checklist y observaciones. Supervisión y administración gestionan excepciones, pautas y cuentas. Auditoría consulta el historial por serie y la bitácora. La interfaz adapta la paleta institucional a un diseño propio de la Clínica. [Manual de identidad visual de INACAP](https://portales.inacap.cl/Assets/uploads/files/INACAP-MANUAL-RRSS-JV.pdf)

## Instalación y ejecución local

Use **Python 3.12** para reproducir el entorno de evaluación. Flask y los datos de zona horaria se instalan desde `requirements.txt`. SQLite viene incluido con Python estándar. Necesita Internet para obtener el código e instalar dependencias. Después puede ejecutar la demostración sin conexión.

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
.venv/bin/python -m flask --app app add-user administracion.demo administrador
.venv/bin/python -m flask --app app import-users docs/cuentas-demo.csv
.venv/bin/python -m flask --app app run --host 127.0.0.1 --port 8000
```

### Windows con PowerShell

```powershell
py -3.12 --version
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app init-db
.\.venv\Scripts\python.exe -m flask --app app add-user administracion.demo administrador
.\.venv\Scripts\python.exe -m flask --app app import-users docs/cuentas-demo.csv
.\.venv\Scripts\python.exe -m flask --app app run --host 127.0.0.1 --port 8000
```

Las rutas anteriores ejecutan el Python del entorno virtual directamente, sin activar scripts de PowerShell. Si `py` no existe pero `python --version` muestra 3.12, use `python` en lugar de `py -3.12`.

### Abrir y usar la aplicación

Abra [Clínica del PC](http://127.0.0.1:8000/). Al crear el administrador, escriba una contraseña de al menos 12 caracteres y confírmela. La terminal puede ocultar lo que escribe. El comando de importación muestra una clave inicial por cuenta. Use solo datos ficticios y guarde las claves fuera de Git.

Los comandos de creación e importación se ejecutan **una vez para cada base nueva**. Para volver a abrir el proyecto, ejecute solo el último comando de su sistema. Use `Ctrl+C` para detener el servidor. La base queda en `instance/clinica.sqlite3`.

### Si algo falta o aparece un error

| Síntoma | Solución |
| --- | --- |
| Python 3.12 falta o tiene otra versión | Instale [Python 3.12](https://www.python.org/downloads/) o [uv](https://docs.astral.sh/uv/getting-started/installation/). Con uv ejecute `uv venv --python 3.12 .venv` para obtener la versión adecuada. Si la carpeta `.venv` se creó con otro Python, renómbrela antes de recrearla. |
| Faltan `venv` o `pip` | Con uv, cree el entorno con el comando anterior. En Linux o macOS instale con `uv pip install --python .venv/bin/python -r requirements.txt`. En Windows use `uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt`. Continúe con `init-db` en el bloque de su sistema. |
| `No module named flask` o `ZoneInfoNotFoundError` | Use el ejecutable de `.venv` y vuelva a instalar `requirements.txt`. Incluye `tzdata` para equipos sin datos de zona horaria. |
| GitHub devuelve `Repository not found` | Inicie sesión con la cuenta habilitada para el repositorio privado. Si ya tiene el código local, puede omitir la clonación. |
| No se encuentra `app.py` o `requirements.txt` | Abra la terminal en la carpeta extraída o clonada que contiene esos archivos. |
| SQLite indica que faltan tablas | Ejecute el comando `init-db` del bloque de su sistema y vuelva a iniciar el servidor. |
| El puerto 8000 está ocupado | Use `--port 8001` en el comando de inicio y abra [http://127.0.0.1:8001/](http://127.0.0.1:8001/). |

La instalación y las pruebas se verificaron en Linux con Python 3.12. Las instrucciones para macOS y Windows usan los comandos propios de cada plataforma. [Entornos virtuales de Python](https://docs.python.org/3.12/library/venv.html) · [Python administrado con uv](https://docs.astral.sh/uv/concepts/python-versions/)

## Recorrido de evaluación

1. Abra **Inscribir mi equipo**. Ese enlace simula la entrada por QR. Inscriba dos equipos con el mismo RUT de prueba `12.345.678-5` y series distintas como `SIM-01` y `SIM-02`. Use un nombre ficticio y un canal de contacto simulado. Autorice la encuesta si desea mostrarla al final.
2. Ingrese como `recepcion.demo`. Abra **Recepción**, busque el RUT y seleccione uno de los equipos. Registre tipo, marca, modelo, serie, accesorios, diagnóstico, trabajo y técnico. Guarde el folio emitido.
3. Ingrese como `tecnico.demo`. Abra la ficha y registre la verificación inicial realizada junto al propietario.
4. Complete el checklist. La ficha conserva el año y la versión de la pauta aplicada.
5. Agregue una observación. Marque una como bloqueante para demostrar que requiere resolución antes de cerrar.
6. Registre la verificación posterior usando las mismas categorías de funcionamiento.
7. Registre el contacto por un canal autorizado. Los intentos sin respuesta conservan la ficha en el paso de contacto.
8. Registre la prueba conjunta y quién retira. Si retira un tercero, registre la referencia de autorización telefónica o por WhatsApp. El prototipo solo registra el contacto y la autorización, que se realizan fuera del sistema.
9. Confirme el estado final y abra el comprobante. Si se autorizó la encuesta, el comprobante ofrece un enlace de un solo uso que registra una puntuación agregada del 1 al 7.

**Supervisión** puede establecer límites de admisión y publicar nuevas versiones del checklist, reasignar técnicos y anular con motivo. **Administración** gestiona cuentas. **Auditoría** consulta la bitácora y el historial por número de serie. La carga masiva de cuentas de la jornada se realiza por CLI.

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
python -m flask --app app backup backups/ensayo.sqlite3
```

El respaldo usa la API de copias de SQLite y comprueba la integridad antes de publicarlo en la ruta indicada. Para un ensayo de restauración, mantenga la base original y ejecute las comprobaciones sobre una copia separada. Las rutas `instance/` y `backups/` están excluidas de Git.

La clave de sesión local se genera en `instance/session.key` con permisos restrictivos. También se admite `CLINICA_SECRET_KEY` desde el entorno. La demostración usa SQLite y se limita a loopback: es reproducible sin servicios externos. El servidor de desarrollo sirve para la evaluación local. La operación con público requiere confirmar el entorno institucional, TLS, autorización y conservación, cifrado del volumen y de las copias, y medir disponibilidad y rendimiento con la carga prevista.

## Correspondencia con el Informe EV3

| Sección del informe | Evidencia en el repositorio |
| --- | --- |
| E. Diseño, flujo y aceptación | [Aplicación y transiciones](app.py) · [Modelo persistente](schema.sql) · [Prueba de atención completa](tests/test_workflow.py#L66) |
| F. Sistemas críticos y seguridad | [Matriz de controles y referencias ISO/OWASP](docs/evaluacion.md#sistemas-críticos-y-comprobaciones) · [Prueba de límites y recuperación](tests/test_workflow.py#L131) |
| Correspondencia con la escala de apreciación | [Trazabilidad RF–HU–CU](docs/evaluacion.md#flujo-y-casos-de-uso) · [Resultados de instalación y pruebas](docs/resultado-de-pruebas.txt) |

La referencia de implementación comprobada es [`83fce37`](https://github.com/VasquezJosue06/clinica-pc/commit/83fce376f03c98d6b42bbe79dc9a0017af0d64b2). El informe conserva la comparación de despliegue como análisis de alternativas para una operación futura.
