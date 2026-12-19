# Seguimiento auditoría anti-slop 001 (2026-12-16)

Proyecto: DiscDrive, UI en `src/discdrive/static/` (`index.html`, `app.css`, `app.js`, `theme.js`).

Modo: AFTER (correcciones aprobadas por el usuario y orientadas a Material 3).

Dirección: Material 3 Design indicado por el usuario. Lectura de diseño: gestor de archivos de utilidad para usuarios de Discord, lenguaje Material 3, diales ENERGY 1 / RHYTHM 1 / MOTION 2 (transiciones y entradas de menús/diálogos solo para explicar cambios de estado).

Archivos modificados: `src/discdrive/static/index.html`, `src/discdrive/static/app.css`, `src/discdrive/static/app.js`. Sin cambios de backend.

## Estado de los 12 hallazgos

1. R-02, em dash en texto visible: corregido. El badge inicial usa `...`, el aviso de vista previa truncada usa `Preview truncated at 1 MB.` y se limpió el em dash del comentario inicial de `app.css`. `grep` sobre `src/discdrive/static/` no devuelve ningún em dash.
2. R-26, acción falsa `Undo?`: corregido. Se eliminó la acción del snackbar al borrar. El borrado no tiene restauración en backend, así que el snackbar solo informa el resultado.
3. R-03, objetivos táctiles menores de 44 px: corregido. Botones, botones circulares (incluidos `.small`, clear search y acciones del panel de subidas), `.crumb`, `#storageDetails`, botones de diálogos, `#previewDownload` y acciones de menú miden al menos 44 px. El checkbox de selección de 20 px queda dentro de un `<label class="file-check">` de 44x44 px que es el área táctil real. El campo de búsqueda móvil mide 46 px de alto dentro de un contenedor de 48 px.
4. R-25, contraste de iconos de tipo de archivo: corregido. Se añadieron tokens `--file-*` para claro y oscuro. En claro: carpeta `#946200` sobre `#f0f4f9` = 4.75:1, audio `#a14a00` = 5.44:1, imagen `#1e7e34` = 4.65:1, vídeo/pdf `#c5221f` = 5.25:1, archivo `#8a4b00` = 6.16:1, código `#0b57d0` = 5.78:1, texto `#5f6368` = 5.48:1. En oscuro todos los iconos superan 5.5:1.
5. R-27, estado de carga en el área de archivos: corregido. `#loadingState` con barra lineal M3 y texto visible, `#fileArea` con `aria-busy="true"` durante la petición. `setLoading()` se usa al cargar carpetas y en la primera búsqueda. Verificado con `fetch` retrasado 600 ms: durante la espera se ve la barra y el área está oculta con `aria-busy="true"`; al resolver, `aria-busy="false"` y la carpeta muestra sus 4 tarjetas.
6. R-12, sombra heredada de Beer en tarjetas: corregido. `.file-card` tiene `box-shadow: none`, fondo tonal `surface-container-high`, radio 16 px, hover con mezcla primaria y selección con `secondary-container` y borde `outline-variant`. La elevación M3 queda reservada a diálogos, menús, panel de subidas, FAB y app bar al hacer scroll.
7. R-11, radio del ítem activo del drawer: corregido. `.side-nav .nav-item.active` gana la especificidad de Beer y el valor computado es `999px` en ambos temas, con forma pill correcta y sin desbordar el padding del sidebar.
8. R-29 / R-31, acento del drawer en oscuro: corregido. El ítem activo usa `secondary-container` y `on-secondary-container` en ambos temas (`#e8eaed` / `#1f1f1f` en claro, `#444746` / `#e3e3e3` en oscuro). El azul primario queda para el CTA de subida y el foco. Se añadió `aria-current="page"` gestionado por `updateNav()`.
9. R-20 / R-31, superficies tonales y divisores: corregido. App bar y sidebar usan `surface`; contenido en `background`; tarjetas en `surface-container-high`; diálogo en `surface-container-high` con scrim M3; panel de subidas en `surface-container-high`; menús en `surface-container`; preview con cabecera `surface-container`, cuerpo `surface-container-lowest` y marco `surface-container-low`. Se quitaron los divisores de 1 px de app bar, sidebar, cabecera de preview y panel de subidas.
10. R-20 / R-31, escala tipográfica y jerarquía de Storage: corregido. Se definieron tokens `--type-*` M3 y se aplicaron a títulos, cuerpo, etiquetas, tarjetas y diálogos. En Storage, `h2` mide 24 px y el `h3` de sección "Discord channels" mide 22 px con estilo propio `.stats-section-title`, sin heredar los 36 px de Beer.
11. R-20, tarjetas de estadísticas sin jerarquía: corregido. `Used` y `Quota` forman el bloque primario `.stats-primary` con tarjetas destacadas de 20 px de padding y valor de 24 px; `Used` usa `primary-container`. Files, Folders, Chunks, Webhooks y Bot quedan agrupados en `.stats-grid` con tarjetas compactas y valor de 19.2 px.
12. R-31, toggle de vista sin estado visible: corregido. Se reemplazó por un segmented button M3 con dos segmentos, iconos `grid_view` y `view_list`, `aria-pressed` sincronizado y estado seleccionado en `secondary-container`. El orden usa un filter chip con icono, etiqueta, caret y estado expandido, y el menú usa `role="menuitemradio"`, `aria-checked` y marca de verificación.

## Oportunidades Material 3 implementadas

- Segmented button Grid/List y filter chip de orden con menú de opciones y estado seleccionado.
- Extended FAB de Upload en móvil (más de 620 px oculta el botón de subida de la app bar y muestra el FAB de 56 px, radio 16 px, `primary-container`). El FAB se oculta cuando el panel de subidas está visible y queda bajo el scrim del drawer móvil.
- Drawer móvil con transición `cubic-bezier(0.05, 0.7, 0.1, 1)`, scrim M3 y elevación 3. App bar sticky que pasa a `surface-container` con elevación 2 al hacer scroll.
- Barras de progreso (almacenamiento, carga, subidas) con pista `surface-container-highest`, relleno redondeado y transición M3.
- Elevaciones M3 consistentes: nivel 1 para tooltips, nivel 2 para menús y app bar con scroll, nivel 3 para diálogos, preview, panel de subidas y FAB.
- Tooltips propios en icon buttons con `data-tooltip`, posicionamiento dentro del viewport y soporte de foco de teclado. Se renombró la clase a `.m3-tooltip` para evitar la colisión con `.tooltip` de Beer CSS.
- Easing M3 y estados hover/focus en botones, navegación, tarjetas y menús. Formas M3 estables al pulsar (sin el colapso cuadrado de Beer en botones pill) y foco visible de 3 px.
- Se corrigió el modelo de caja de los botones (`border-box`, margen 0) para que los márgenes y tamaños de Beer no descentren el drawer ni los botones de la app bar.

## Verificación

- Chrome headless con el servidor local en `http://127.0.0.1:3000/`, escritorio 1440x1000 y móvil 390x844, temas claro y oscuro.
- Sin overflow horizontal en escritorio ni móvil (`scrollWidth === clientWidth`).
- Sin excepciones ni errores de consola tras recargar, ordenar, cambiar vista, abrir Storage, navegar a carpeta, abrir y cerrar preview, abrir/cerrar diálogo de nueva carpeta y abrir/cerrar sidebar móvil.
- Contraste medido en claro: nombre de tarjeta 14.15:1, subtítulo 8.06:1, nav activo 12.57:1, texto de almacenamiento 8.51:1, input de búsqueda 14.15:1. En oscuro los iconos medidos van de 6.86:1 a 9.58:1.
- Objetivos táctiles móviles: todos los controles visibles miden 44 px o más, salvo el input checkbox de 20 px que está contenido en el label táctil de 44x44 px.
- Panel de subidas, snackbar con acción, diálogo de nueva carpeta (44 px tras animación), preview (cabecera, botón de descarga y cierre de 44 px), menú de orden (filas de 44 px) y FAB (117x56 px) verificados por medición.
- `pytest -q`: 53 pruebas superadas.

## Notas de mantenimiento

- `app.css` mantiene los tokens M3 de color y añade tokens de elevación, easing y escala tipográfica. Cualquier componente nuevo debe usar los tokens `--surface-container-*`, `--md-elevation-*` y `--type-*` en lugar de valores sueltos.
- Si en el futuro el backend añade restauración de borrados, el snackbar de borrado puede recuperar una acción real; hasta entonces no debe mostrarse una acción de Undo.
