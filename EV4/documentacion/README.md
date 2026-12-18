# Entrega EV4

- [Informe EV4](Informe-EV4-TI3043-Clinica-PC.docx)
- [Presentación de 10 minutos](Presentacion-oral-EV4-Josue-Vasquez-Jara.pptx)
- [Guion y explicación de las 11 diapositivas](Guion-EV4.txt)
- [UML v1.3 de casos de uso](diagramas/Casos%20de%20uso%20EV4.svg) y [diagrama de actividades](diagramas/Actividades%20EV4.svg), con sus fuentes Graphviz en la misma carpeta.

La presentación incluye los resultados del ensayo original. La copia pública remite a las instrucciones de ejecución desde el repositorio. El QR y el dominio usados durante la exposición se retiraron de esta copia al apagar el servidor personal.

## Resultados y trazabilidad

| Requisito | Resultado observado | Evidencia publicada |
| --- | --- | --- |
| Inscripción, recepción y derivación | Dos fichas ficticias aparecieron en Recepción sin recargar y se derivaron a técnicos distintos mientras siete cuentas mantenían sesión. | [Ensayo público](evidencias/evidencia-demo-publica-nueve-sesiones/recorrido.txt) |
| Checklist, observaciones, contacto y cierre | La respuesta «No» y la observación pendiente bloquearon el avance. Ambas fichas del ensayo quedaron Operativas y sus encuestas se recuperaron al recargar. | [Ensayo público](evidencias/evidencia-demo-publica-nueve-sesiones/recorrido.txt) |
| EV3-01 · Tope de admisiones | Con un solo cupo se admitió una ficha y la segunda quedó pendiente. Al subir el tope pudo confirmarse la segunda. | [Reprueba del tope y pautas](evidencias/evidencia-tope-pautas/recorrido.txt) |
| EV3-02 · Pauta anual | Una ficha mantuvo la pauta v1 y sus respuestas tras publicar v2. Una ficha nueva recibió v2. El cambio de año se verificó con reloj simulado. | [Reprueba](evidencias/evidencia-tope-pautas/recorrido.txt) · [Cambio de año](evidencias/evidencia-tope-pautas/cambio-anual.txt) |
| Acceso por rol y sesión | Recepción anónima devolvió 401. Supervisor recibió 200 en sus vistas y 403 al solicitar Recepción. | [Registro HTTPS del ensayo](evidencias/evidencia-owasp-publica/verificacion-https.txt) |
| HTML autónomo | Se verificaron inscripción, sesión local por rol, atención hasta cierre, consulta por código y encuesta con cero solicitudes HTTP o HTTPS. | [Regresión en navegador](evidencias/evidencia-html-autonomo/navegador.txt) |

En UML v1.3, la comprobación del cupo aparece al confirmar Recepción y la pauta vigente se fija al iniciar Checklist. Los controles ISO/IEC 27002:2022 que se vincularon con esas correcciones fueron 8.28 y 8.29 para el tope, y 8.32 y 8.29 para el versionado y su prueba. Los resultados corresponden a los escenarios documentados y la aceptación formal quedó pendiente.

## Reprueba de la descarga pública

Las dos variantes EV4 se volvieron a comprobar en una copia descargada sin sesión de GitHub. El servidor pasó su suite y el recorrido en navegador. El HTML autónomo pasó hasta cierre, comprobante y encuesta con la red deshabilitada. El [registro de ampliación](../../pruebas-descarga-publica/) conserva los resultados y los archivos de evidencia.
