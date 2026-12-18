# Reprueba del ZIP con carpetas independientes

El 18 de diciembre de 2026 se descargó el ZIP público sin sesión de GitHub. La revisión ensayada fue [0a63890](https://github.com/VasquezJosue06/clinica-pc/tree/0a63890a5d905960d53a551be5f976a5f89a0c9b). Cada carpeta de prototipo se copió a una ubicación aislada y se siguió su `INSTRUCCIONES.txt`. Las dos variantes con servidor instalaron sus dependencias en entornos Python 3.12 propios.

| Variante | Resultado |
| --- | --- |
| EV3 con Flask | Preparó la base con las 15 recepciones de muestra. Inscripción y acceso respondieron HTTP 200 en el puerto documentado. Aprobaron las 11 pruebas, incluido el recorrido completo. |
| EV4 con servidor | Arrancó en el puerto documentado y pasó las 12 pruebas. En navegador, la ficha PC-0001 cerró Operativa y su encuesta persistió. Se comprobaron el permiso por rol, el bloqueo por tope 1, la pauta v2 conservada y la aplicación de la v3 a la siguiente ficha. |
| EV4 autónomo | Abrió por `file://` sin internet. Se completó una ficha hasta cierre, comprobante y encuesta. Se probaron cupo, pautas y permisos, con cero solicitudes HTTP o HTTPS. |

En ambas variantes EV4 se probaron RUT inválido, checklist con «No», observación bloqueante, contacto sin respuesta, autorización de retiro por tercero, rechazo de un código de consulta incorrecto y registro del cierre. Los casos se ejecutaron con datos ficticios.

LibreOffice abrió los dos ejemplares del informe EV3 con 26 páginas cada uno, el informe EV4 con 18 páginas y la PPT con 11 diapositivas. Se comprobaron 27 destinos locales en esos archivos.

Las instancias de prueba se detuvieron al terminar. El servidor de la presentación, su túnel y su arranque automático permanecieron apagados. La prueba no usó el antiguo QR público.
