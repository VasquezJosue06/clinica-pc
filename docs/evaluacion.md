# Trazabilidad y evidencia de la EV3

## Lectura junto al Informe EV3

La sección E del informe describe el flujo y los criterios de aceptación. La sección F vincula los sistemas críticos con controles y resultados. La matriz de la escala remite a esta evidencia para los tres indicadores prácticos del criterio 3.1.3.

El piloto se verificó a partir del commit [`83fce37`](https://github.com/VasquezJosue06/clinica-pc/commit/83fce376f03c98d6b42bbe79dc9a0017af0d64b2). Los resultados y las condiciones del ensayo están en [resultado-de-pruebas.txt](resultado-de-pruebas.txt).

## Flujo y casos de uso

| EV2 | Requerimientos | Evidencia en el prototipo |
| --- | --- | --- |
| CU-01 | RF-01 y RF-11, HU-01 y HU-10 | `register` y `registered` en `app.py`. RUT, consentimiento versionado, selección de canales y comprobante. |
| CU-02 | RF-02, RF-03, RF-04 y RF-15, HU-02, HU-04 y HU-14 | `receive`, `admit_order` y `check_limits`. Selección y registro de equipo, accesorios, diagnóstico, trabajo, folio, derivación y límite de admisión. |
| CU-03 | RF-05, HU-03 | `advance`, acción `initial`. Condición inicial, detalle y confirmación conjunta. |
| CU-04 | RF-06 y RF-07, HU-05 y HU-06 | `advance`, acciones `checklist`, `note`, `notes_done` y `resolve`. Pauta versionada y observaciones con autor y bloqueo. |
| CU-05 | RF-08, HU-07 | `advance`, acción `final`. Misma clasificación de condición y comparación de resultados en la ficha. |
| CU-06 | RF-09, RF-10, RF-12 y RF-15, HU-08, HU-09, HU-12 y HU-14 | `advance`, acciones `contact`, `joint` y `close`. Contacto autorizado, prueba conjunta, retiro, estado final, comprobante y encuesta. |
| CU-07a y CU-07b | RF-13 y RF-14, HU-11 y HU-13 | `history`, `audit_view`, `update_order`, `update_settings` e `import-users`. Historial, bitácora, reasignación, anulación y cuentas. |

`schema.sql` conserva Propietario, Dispositivo, Ficha de Atención, Checklist, Observación y Estado. Las consultas y escrituras se concentran en el servidor. Las reglas de admisión y transición se aplican dentro de transacciones. Cada registro histórico preserva la pauta y los datos técnicos aplicados a esa atención.

## Sistemas críticos y comprobaciones

| Área | Control aplicado | Verificación incluida |
| --- | --- | --- |
| Acceso · OWASP A01/A07 | Cuenta individual, contraseñas con scrypt, roles configurables y permisos comprobados en servidor. Las operaciones de un técnico se limitan a las fichas asignadas. CSRF, cookie HttpOnly/SameSite, expiración y límite de intentos. | El propietario queda fuera del panel, otro técnico recibe 403 y recepción no puede cambiar el estado técnico. Las pruebas de roles comprueban creación, asignación, revocación durante una sesión y migración de SQLite. |
| Datos y configuración · A02/A04 | Sin datos de contacto en comprobante público ni en bitácora. Clave de sesión y base local fuera de Git. Cabeceras CSP y no-store. | Se verifica la respuesta pública y la ausencia del contacto en la vista de auditoría. |
| Validación e integridad · A05/A06/A08 | Validación de RUT y campos en servidor, SQL parametrizado, plantillas con escape, controles de orden del flujo, claves foráneas y restricción de admisión por equipo. | RUT inválido, autorización ausente, admisión repetida, nota mostrada como texto, cierre adelantado y cierre con nota bloqueante. |
| Auditoría · A09 | Fecha UTC, acción, rol, cuenta y referencia interna. La aplicación y los triggers de SQLite impiden editar o borrar eventos mediante sus operaciones normales. | Se verifica trazabilidad y rechazo de borrado mediante SQL directo. El control no sustituye la custodia del archivo SQLite. |
| Continuidad · A10 | Transacción con reversión y copia consistente mediante `backup`. | Se abre la copia independiente, se valida su integridad y se consulta el estado restaurado. |
| Configuración · A03 | Dependencias fijadas, repositorio Git, datos ficticios excluidos salvo los ejemplos de prueba. | Instalación documentada y ejecución reproducible de las pruebas. |

Estas verificaciones son evidencia de desarrollo. El ensayo local descrito más abajo mide un escenario controlado. La aceptación del evento requiere mediciones en la red de la sede y una revisión de accesibilidad con tecnologías de asistencia.

## Atención con datos técnicos pendientes

La inscripción acepta equipos que no encienden y permite dejar en blanco marca, modelo y serie. Cada equipo sin serie recibe una referencia de preinscripción distinta, incluso si comparte propietario. Recepción puede completar la información o admitir el equipo con el folio de atención. Una ficha abierta permite incorporar una serie verificada, y el historial admite búsqueda por serie o folio. La prueba `test_intake_without_equipment_data_or_power` verifica la inscripción, la admisión, el registro posterior y el rechazo del vínculo con otro equipo que ya tiene ficha abierta.

## Roles configurables

`rbac.py` define el catálogo de operaciones y los perfiles iniciales. `schema.sql` relaciona cada cuenta con su rol y cada rol con sus permisos. La interfaz permite crear y editar roles y asignarlos a cuentas. Los controles en servidor vuelven a comprobar los permisos al modificar fichas o accesos, y mantienen la restricción por ficha asignada. [NIST RBAC](https://csrc.nist.gov/glossary/term/role_based_access_control) · [Guía de autorización OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)

## Verificación de la entrega actual

La consulta pública valida el RUT y el código de una inscripción. Muestra el estado y habilita el comprobante cuando la ficha se cierra. El historial del personal lista las fichas y filtra por serie o folio. Desactivar una cuenta invalida sus sesiones anteriores, incluso si luego se reactiva.

Las pautas se publican manualmente o a partir de los ejemplos PDF, Word y Excel de la carpeta `pautas/`. La exportación genera un PDF de la versión seleccionada. Al abrir el checklist pendiente, el sistema presenta la pauta vigente y rechaza un formulario que haya quedado abierto con otra versión. La versión guardada queda asociada a la ficha.

## Ensayo local del piloto

El 27 de noviembre de 2026 se probó Flask con SQLite temporal y clientes HTTP en el mismo equipo. Participaron 30 sesiones con cookies independientes y una combinación de inscripción, recepción, consulta de fichas técnicas e historial. El ensayo excluyó el inicio de sesión y la descarga de recursos del navegador.

| Comprobación | Resultado local |
| --- | --- |
| 30 sesiones simultáneas, tres rondas | 270 solicitudes con el estado HTTP esperado, 36 inscripciones distintas, p95 de 373,5 ms y máximo de 410,6 ms. |
| 30 intentos de acceso desde una misma IP | 20 accesos correctos y 10 respuestas HTTP 429. La configuración de red de la sede determinará si los puestos comparten una IP visible para Flask. |
| Respaldo y restauración | Copia de 167.936 bytes en 3,8 ms. Restauración, comprobación de integridad, inicio de sesión y consulta de historial en 352,1 ms. Se recuperaron 15 fichas y 51 inscripciones. |
| Accesibilidad | Ocho pantallas revisadas a 320 px. Se comprobaron etiquetas, teclado, enlace de salto, foco del diálogo y contraste de muestra. Se corrigió el desbordamiento de una fila de cuentas. La revisión es parcial. |

Se simuló una escritura posterior al respaldo. El registro quedó fuera al restaurar, como corresponde a una copia de un momento anterior. Las metas de RTO y RPO dependen del procedimiento operativo y de la frecuencia de respaldos de la sede.

La tarifa de referencia se verificó en USD 13 al mes con una instancia de USD 12 y 20 GB de snapshots a USD 0,05 por GB-mes. La infraestructura académica publicada por INACAP incluye laboratorios en San Pedro de la Paz. Quedan pendientes la confirmación del presupuesto aprobado y la asignación de VM, red y respaldo para este proyecto. [Tarifas de AWS Lightsail](https://aws.amazon.com/lightsail/pricing/) · [Información de la sede](https://portales.inacap.cl/noticias/destacadas/2019/nueva-sede-san-pedro-de-la-paz-inicia-actividades-academicas-en-marzo-de-2020-con-oferta-de-17-carreras?page=1414)

### Ensayo de margen con 45 sesiones

Se aumentó el margen de la aplicación para las redes con una IP compartida. El acceso, la inscripción y la consulta admiten hasta 90 solicitudes por IP y por ventana de diez minutos, con contadores independientes. El acceso cuenta hasta diez fallos de autenticación por cuenta e IP. Un acceso correcto borra ese contador y sigue sujeto al límite general por IP. El servidor limita a ocho las verificaciones simultáneas de contraseña por proceso.

| Comprobación | Resultado local después del ajuste |
| --- | --- |
| 45 sesiones, tres rondas de uso mixto | 405 solicitudes con el estado esperado, 54 inscripciones distintas, p95 de 560,9 ms y máximo de 677,1 ms. |
| 45 accesos simultáneos con cuentas distintas desde una IP | 45 accesos correctos y p95 de 3.597,9 ms. |
| 45 consultas públicas simultáneas | 45 respuestas correctas y p95 de 402,0 ms. |
| Intentos repetidos contra la misma cuenta | Las pruebas automatizadas verifican que los accesos correctos no agotan el contador por cuenta, que un acceso correcto borra los fallos previos y que la combinación de cuenta e IP queda bloqueada después de diez fallos en la misma ventana. |
| Restauración | Integridad e historial verificados en 229,3 ms, con 15 fichas y 69 inscripciones recuperadas. |

El ensayo de 45 sesiones superó en 50 % la concurrencia prevista y mantuvo el p95 operativo por debajo de dos segundos. La ráfaga de autenticación se midió por separado y superó los dos segundos. Falta validar ambos escenarios en el equipo y la red de la sede.

La ejecución es reproducible con `python -m tools.verify_pilot`. El [archivo de resultados](resultado-piloto.json) registra los tiempos por flujo y los datos recuperados en una instalación limpia de Linux. La estimación de USD 13 equivale aproximadamente a CLP 13.493 al tipo de cambio observado de CLP 1.037,91 por dólar del 27 de noviembre de 2026. [Publicación oficial del Banco Central](https://www.bcentral.cl/documents/33528/133262/Transcripci%C3%B3n%2BOficial%2B1154.pdf/b52fff50-beb2-d623-43ca-0a2deb88097d?t=1795780537285)

## Referencias aplicadas

- [ISO/IEC/IEEE 12207:2026](https://www.iso.org/standard/90219.html). Se aplica como marco de ciclo de vida con requisitos trazados, incrementos XP, verificación reproducible y control de configuración.
- [ISO/IEC 25010:2023](https://www.iso.org/standard/78176.html). Orienta los criterios de funcionamiento, uso, confiabilidad y seguridad. Las metas de carga, disponibilidad y recuperación del informe deben medirse en el entorno elegido.
- [ISO/IEC 27001:2022](https://www.iso.org/standard/27001) e [ISO/IEC 27002:2022](https://www.iso.org/standard/75652.html). Sirven de referencia para acceso, gestión de secretos, bitácora y respaldo. La certificación requiere evaluar el sistema de gestión de la organización.
- [OWASP Top 10:2025](https://top10.owasp.org/2025/0x00_2025-Introduction/) y [ASVS 5.0.0](https://asvs.owasp.org/). Fundamentan el mapa de riesgos y la verificación de controles del prototipo.
- [Ley 19.628](https://www.bcn.cl/leychile/navegar?idNorma=141599), [Ley 21.719](https://www.bcn.cl/leychile/navegar?idNorma=1209272) y [Ley 21.855](https://www.bcn.cl/leychile/navegar?idNorma=1230520). El piloto registra la versión del aviso y las autorizaciones por finalidad. Antes de operar con datos reales, la sede debe determinar la base de tratamiento, el mecanismo de autorización, la retención y el canal para derechos. La reforma entrará en vigor el 15 de octubre de 2027.
- [Ley 21.459](https://www.bcn.cl/leychile/navegar?idNorma=1177743) y [Ley 21.663](https://www.bcn.cl/leychile/navegar?idNorma=1202434). Orientan el análisis de acceso indebido, integridad y respuesta a incidentes. La sede determina los deberes institucionales que correspondan.
- [Código de Ética INACAP](https://digital.inacap.cl/documentos/codigo-etica.pdf), [Código ACM](https://www.acm.org/code-of-ethics) y [manual de identidad visual INACAP](https://portales.inacap.cl/Assets/uploads/files/INACAP-MANUAL-RRSS-JV.pdf). Referencias de responsabilidad, privacidad, confidencialidad e identidad visual.

## Decisiones de implementación

Se eligieron Flask, plantillas del servidor y SQLite para ejecutar la evaluación local con pocas dependencias. La versión de informes mantiene su análisis de alternativas de despliegue. La nube, el cifrado de copias y la retención de datos son decisiones de operación sujetas al entorno y la política de la sede. Las referencias normativas respaldan el diseño, junto con la evidencia funcional de esta entrega.
