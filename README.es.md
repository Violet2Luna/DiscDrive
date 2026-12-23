<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/brand/logo-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/readme/brand/logo-light.svg">
    <img src="assets/readme/brand/logo-light.svg" width="72" height="72" alt="">
  </picture>
</p>

<h1 align="center">DiscDrive</h1>

<p align="center">Un drive pequeño y autoalojado que usa Discord como backend de almacenamiento. Explora, sube, previsualiza, mueve y elimina archivos desde una interfaz web con diseño Material similar a Google Drive, o sincroniza carpetas con la línea de comandos <code>ddrive</code>. Los metadatos viven en SQLite; los bytes viven en canales de Discord como adjuntos divididos en fragmentos (chunks).</p>

<p align="center">
  <a href="README.md">English</a> · <a href="http://localhost:3000/api/docs">Documentación de la API</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/showcase-dark.png">
    <img src="assets/readme/showcase-light.png" width="100%" alt="Interfaz web de DiscDrive con archivos de ejemplo en tema claro y oscuro">
  </picture>
</p>

## Contenido

- [Qué hace](#qué-hace)
- [Tecnologías](#tecnologías)
- [Requisitos](#requisitos)
- [Instalación](#instalación)
- [Uso](#uso)
- [Configuración](#configuración)
- [Cómo funciona](#cómo-funciona)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Limitaciones y uso responsable](#limitaciones-y-uso-responsable)
- [Aviso de IA](#aviso-de-ia)
- [Descargo de responsabilidad](#descargo-de-responsabilidad)
- [Estado](#estado)
- [Licencia](#licencia)

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/features-dark.svg"><img src="assets/readme/sections/features-light.svg" height="28" align="top" alt=""></picture> Qué hace

<table>
  <tr>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/files-dark.svg">
          <img src="assets/readme/features/files-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Archivos</b>
      </p>
      <p>Sube, descarga, renombra, mueve y elimina archivos y carpetas. Árbol virtual de carpetas y operaciones recursivas.</p>
    </td>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/browse-dark.svg">
          <img src="assets/readme/features/browse-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Navegación</b>
      </p>
      <p>Vistas de cuadrícula y lista, migas de pan, orden por nombre, fecha, tamaño o tipo. Adaptable a teléfonos, tabletas y escritorio.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/find-dark.svg">
          <img src="assets/readme/features/find-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Búsqueda</b>
      </p>
      <p>Búsqueda en todo el drive desde el servidor, mostrando la ruta de cada resultado.</p>
    </td>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/review-dark.svg">
          <img src="assets/readme/features/review-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Vista previa</b>
      </p>
      <p>Imágenes (JPEG XL con conversión automática a JPG cuando el navegador no lo admite), vídeo con cambio de pista de audio y subtítulos (Video.js 10 y transcodificación con FFmpeg en el servidor, con reproducción directa como alternativa), audio, PDF y texto/código. Las peticiones HTTP por rangos permiten avanzar rápido en vídeos y audio.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/organise-dark.svg">
          <img src="assets/readme/features/organise-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Organización</b>
      </p>
      <p>Selección múltiple, arrastrar y soltar para mover entre carpetas, y arrastrar archivos del escritorio para subirlos.</p>
    </td>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/manage-dark.svg">
          <img src="assets/readme/features/manage-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Gestión</b>
      </p>
      <p>Estadísticas de almacenamiento, uso por canal, cuota blanda, progreso de subida y descarga ZIP de carpetas o selecciones.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/theme-dark.svg">
          <img src="assets/readme/features/theme-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Tema</b>
      </p>
      <p>Paletas Material 3 clara y oscura generadas desde una semilla; sigue la preferencia del dispositivo salvo que se cambie a mano.</p>
    </td>
    <td width="50%" valign="top">
      <p>
        <picture>
          <source media="(prefers-color-scheme: dark)" srcset="assets/readme/features/cli-dark.svg">
          <img src="assets/readme/features/cli-light.svg" width="56" height="56" alt="">
        </picture>
        <br><b>Línea de comandos</b>
      </p>
      <p>La CLI <code>ddrive</code> sincroniza carpetas, busca, mueve y elimina elementos mediante la API del servidor con progreso de Rich.</p>
    </td>
  </tr>
</table>

DiscDrive es pequeño a propósito: un proceso FastAPI, un archivo SQLite, sin cola
de trabajadores, sin ORM y sin paso de compilación del frontend.

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/stack-dark.svg"><img src="assets/readme/sections/stack-light.svg" height="28" align="top" alt=""></picture> Tecnologías

- Python 3.11+ con FastAPI y Uvicorn
- SQLite mediante `aiosqlite` (modo WAL), sin migraciones
- `httpx` para la API REST de Discord y el cliente HTTP de la CLI
- Rich para colores, tablas y barras de progreso en la CLI
- HTML, CSS y módulos ES sin compilación
- Tokens de color Material 3 generados desde una semilla con `tools/scheme.mjs`
  (`src/discdrive/static/tokens.css` y `palette.json`); los iconos del README
  se generan desde la misma paleta con `tools/make-feature-icon.mjs`
- Google Sans Flex, Material Symbols Rounded y
  [Video.js 10](https://videojs.org/) desde una CDN, más hojas de estilos propias
- Capturas de ejemplo claras y oscuras e iconos SVG en `assets/readme/`
- FFmpeg/ffprobe en el servidor para las vistas previas HLS (incluido en la
  imagen Docker; opcional en instalaciones locales, que usan reproducción directa
  si falta)
- `uv` para dependencias; `pytest` y `ruff` para las comprobaciones

## Requisitos

- Python 3.11+ y `uv`, o Docker
- Un servidor de Discord donde puedas crear webhooks
- Opcional: FFmpeg y ffprobe en el servidor para las vistas previas HLS (incluidos en la imagen Docker)
- No hace falta una base de datos externa; SQLite y la clave de cifrado se crean en `DATA_DIR`

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/quick-start-dark.svg"><img src="assets/readme/sections/quick-start-light.svg" height="28" align="top" alt=""></picture> Instalación

```bash
git clone https://github.com/Violet2Luna/DiscDrive.git
cd DiscDrive
uv sync
uv run python app.py
```

Abre <http://localhost:3000>. En el primer arranque:

- Si `discdrive.key` no existe en `DATA_DIR` (`./var` por defecto), DiscDrive
  genera una clave aleatoria AES-256 con permisos `0600` y muestra un aviso en
  el registro. **Guarda una copia de `discdrive.key` en un lugar seguro**: si la
  pierdes, los archivos cifrados no se podrán recuperar.
- Si `discdrive.db` no existe en `DATA_DIR`, DiscDrive crea e inicializa la base
  de datos SQLite automáticamente.
- Si `.env` no existe (o `DISCORD_WEBHOOKS` está vacío), la interfaz web muestra
  una pantalla de configuración inicial donde confirmas la copia de seguridad de
  `discdrive.key`, añades tus URLs de webhook, el token del bot (opcional) y el
  codificador de vistas previas de vídeo, y se guarda todo en `.env` (permisos
  `0600`). Los cambios se aplican al momento sin reiniciar.

Si prefieres configurar manualmente antes de arrancar:

```bash
cp .env.example .env
# edita .env y define DISCORD_WEBHOOKS (y opcionalmente DISCORD_BOT_TOKEN)
```

La documentación de la API está en <http://localhost:3000/api/docs>.

Comprobaciones:

```bash
uv run ruff check src tests app.py
uv run pytest
```

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/docker-dark.svg"><img src="assets/readme/sections/docker-light.svg" height="22" align="top" alt=""></picture> Docker

```bash
cp .env.example .env
# edita .env
docker build -t discdrive .
docker run --rm -p 3000:3000 --env-file .env -v discdrive-data:/data discdrive
```

Abre <http://localhost:3000>. La base de datos y los archivos temporales viven
en el volumen `discdrive-data`, montado en `/data` (`DATA_DIR` dentro del
contenedor es siempre `/data`).

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/systemd-dark.svg"><img src="assets/readme/sections/systemd-light.svg" height="22" align="top" alt=""></picture> systemd

Se incluye una unidad en [`discdrive.service`](discdrive.service). Asume que la
aplicación vive en `/opt/discdrive`, se ejecuta como el usuario `discdrive` y
guarda los datos en `/var/lib/discdrive`:

```bash
sudo useradd --system --home /opt/discdrive --shell /usr/sbin/nologin discdrive
sudo install -d -o discdrive -g discdrive /opt/discdrive /var/lib/discdrive
sudo rsync -a --exclude .venv --exclude var --exclude .env ./ /opt/discdrive/
sudo cp .env /opt/discdrive/.env
sudo chown discdrive:discdrive /opt/discdrive/.env
sudo -u discdrive uv sync --project /opt/discdrive
sudo cp discdrive.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now discdrive
```

La unidad fuerza `DATA_DIR` a `/var/lib/discdrive` y protege el resto del sistema
de archivos. Si mueves la aplicación, actualiza `WorkingDirectory`, las rutas y
`ReadWritePaths`. Registros: `journalctl -u discdrive -f`.

Pon un proxy inverso con TLS (Caddy, nginx, Traefik) delante antes de exponer el
servicio fuera de una red de confianza.

## Uso

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/cli-dark.svg"><img src="assets/readme/sections/cli-light.svg" height="22" align="top" alt=""></picture> Línea de comandos

El script `ddrive` (y `python app.py`) habla con un servidor DiscDrive en
ejecución a través de su API HTTP. Así puede apuntar a una instancia local o
remota, mostrar progreso en vivo con Rich (velocidad, ETA y fragmentos) y dejar
las subidas en el servidor. Inicia el servidor antes de usar la CLI.

Por defecto la CLI se conecta a `http://127.0.0.1:$PORT` (puerto `3000`). Define
`DISCDRIVE_URL` o pasa `--server URL` para otro servidor. Si el servidor usa
`AUTH`, pasa `--auth USUARIO:CONTRASEÑA` o define `DISCDRIVE_AUTH` (si falta, la
CLI usa `AUTH` de `.env`).

```bash
# Subir un archivo
ddrive up ./report.pdf /documents/report.pdf

# Subir una carpeta de forma recursiva (se crean las carpetas remotas que falten)
ddrive up ./photos /backups/photos

# Enviar varios archivos a la vez (2 por defecto, máximo 16)
ddrive up ./photos /backups/photos --jobs 4

# Descargar un archivo o una carpeta completa
ddrive down /documents/report.pdf ./report.pdf
ddrive down /backups/photos ./restored

# Inspeccionar y gestionar el árbol remoto
ddrive ls /
ddrive ls -l /backups
ddrive search report
ddrive mkdir /backups/2026
ddrive mv /backups/old /backups/2026/old
ddrive rm /backups/2026/old -y
ddrive stats

# Servidor remoto con autenticación
ddrive --server https://drive.example --auth alice:secret ls /
```

Las subidas muestran dos fases de progreso, primero los bytes enviados al
servidor y después los bytes confirmados por Discord, además de progreso por
archivo y global, velocidad, ETA, recuento de fragmentos y un resumen final.

Opciones útiles:

| Comando | Opción | Significado |
| --- | --- | --- |
| `up`, `down` | `-j N`, `--jobs N` | Archivos simultáneos (1-16, por defecto 2). |
| `up` | `--no-overwrite` | Omite los archivos que ya existen en remoto. |
| `up`, `down` | `--dry-run` | Muestra lo que haría sin transferir nada. |
| `down` | `--no-overwrite` | Omite los archivos locales que ya existen. |
| `rm` | `-y`, `--yes` | No pide confirmación. |
| global | `--server URL` | URL del servidor (o `DISCDRIVE_URL`). |
| global | `--auth USUARIO:CONTRASEÑA` | Credenciales HTTP Basic (o `DISCDRIVE_AUTH` / `AUTH`). |
| global | `--env RUTA` | Lee un archivo `.env` concreto. |

Las rutas remotas son siempre absolutas desde la raíz del drive (`/` es “Mi
unidad”). Las rutas locales relativas se resuelven desde el directorio actual.
Los enlaces simbólicos se omiten. Los archivos remotos existentes se reemplazan
por defecto.

Los mismos comandos funcionan a través del archivo de entrada, por ejemplo
`python app.py up ./fotos /copias/fotos`.

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/api-dark.svg"><img src="assets/readme/sections/api-light.svg" height="22" align="top" alt=""></picture> API

La interfaz usa la misma API JSON documentada en `/api/docs`:

| Método | Ruta | Uso |
| --- | --- | --- |
| `GET` | `/api/health` | Comprobación de salud; siempre accesible sin auth. |
| `GET` | `/api/config` | Resumen público de configuración, sin secretos. |
| `GET` | `/api/setup` | Estado del primer arranque (`.env`, `discdrive.key` y `discdrive.db`). |
| `POST` | `/api/setup` | Completa la configuración inicial, escribe `.env` (`0600`) y aplica los ajustes sin reiniciar. Devuelve `409` una vez configurado. |
| `GET` | `/api/nodes?parent_id=root` | Lista una carpeta con su ruta. |
| `GET` | `/api/nodes/{id}` | Obtiene un elemento y su ruta. |
| `POST` | `/api/folders` | Crea una carpeta. |
| `PATCH` | `/api/nodes/{id}` | Renombra y/o mueve un elemento. |
| `DELETE` | `/api/nodes/{id}` | Elimina un elemento y su contenido. |
| `POST` | `/api/upload` | Subida multipart (`file`, `parent_id`, `overwrite`). |
| `GET` | `/api/files/{id}/download` | Descarga con soporte de rangos. |
| `GET` | `/api/files/{id}/preview` | Los mismos bytes con disposición `inline`; añade `?format=jpg` para convertir JPEG XL a JPG. |
| `GET` | `/api/files/{id}/media` | Prepara una vista previa de vídeo y devuelve la URL del manifiesto y las pistas de audio y subtítulos. |
| `GET` | `/api/files/{id}/media/{path}` | Sirve las listas HLS, los segmentos y los subtítulos WebVTT generados. |
| `GET` | `/api/search?q=...` | Busca por nombre. |
| `GET` | `/api/stats` | Estadísticas del drive y de cada canal. |
| `GET` | `/api/archive?ids=a,b` | ZIP de archivos y carpetas. |

Si defines `AUTH`, todas las rutas excepto `/api/health` piden autenticación HTTP
Basic. El navegador muestra el diálogo de credenciales; la CLI usa
`--auth USUARIO:CONTRASEÑA` o `DISCDRIVE_AUTH` (y si falta, `AUTH` de `.env`).

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/configuration-dark.svg"><img src="assets/readme/sections/configuration-light.svg" height="28" align="top" alt=""></picture> Configuración

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/discord-dark.svg"><img src="assets/readme/sections/discord-light.svg" height="22" align="top" alt=""></picture> Preparar Discord

Necesitas un servidor de Discord donde puedas crear webhooks.

1. Crea uno o varios canales de texto. Más canales reparten los fragmentos y
   permiten subidas en paralelo.
2. En cada canal: **Editar canal → Integraciones → Webhooks → Nuevo webhook** y
   copia la URL.
3. Pega las URLs en la configuración inicial de la interfaz web o escríbelas en
   `.env` separadas por comas:

   ```env
   DISCORD_WEBHOOKS=https://discord.com/api/webhooks/123/abc,https://discord.com/api/webhooks/456/def
   ```

4. **Muy recomendado:** crea un bot, invítalo al servidor y dale **Ver canales**,
   **Leer historial de mensajes** y **Gestionar mensajes** en esos canales. Pon su
   token en `DISCORD_BOT_TOKEN`. El bot permite renovar las URLs caducadas y
   borrar los mensajes al eliminar archivos. No necesita el intent de contenido
   de mensajes.

Sin token de bot DiscDrive sigue funcionando, pero las URLs de los adjuntos de
Discord están firmadas y caducan: los archivos antiguos pueden dejar de
descargarse, y al borrar un archivo sus fragmentos se quedan en Discord.

Todo se configura con variables de entorno, también desde `.env`.

| Variable | Por defecto | Descripción |
| --- | --- | --- |
| `DISCORD_WEBHOOKS` | vacío | **Obligatorio.** URLs de webhook separadas por comas. |
| `DISCORD_BOT_TOKEN` | vacío | Token de bot opcional para renovar URLs y borrar mensajes. |
| `DISCORD_WEBHOOK_USERNAME` | vacío | Nombre para las publicaciones por webhook (vacío: el del bot). |
| `DISCORD_WEBHOOK_AVATAR_URL` | vacío | Avatar (URL) para los webhooks (vacío: el del bot). |
| `DISCORD_BOT_GATEWAY` | `true` | Mantener al bot online con una conexión de gateway. |
| `DISCORD_BOT_PRESENCE` | vacío | Texto de actividad «Watching …» del bot cuando está inactivo (vacío: DiscDrive). |
| `DISCORD_BOT_UPLOAD_PRESENCE` | `true` | Mientras hay subidas activas, las muestra como actividad «Playing …» del bot (cantidad y progreso) por el gateway; al terminar restaura el texto Watching. |
| `HOST` | `0.0.0.0` | Dirección de escucha de `app.py`. |
| `PORT` | `3000` | Puerto HTTP. |
| `LOG_LEVEL` | `info` | `critical`, `error`, `warning`, `info`, `debug` o `trace`. |
| `DATA_DIR` | `./var` | Base de datos SQLite, clave de cifrado (`discdrive.key`) y directorio temporal de archivos ZIP. |
| `AUTH` | vacío | Autenticación HTTP Basic opcional con formato `usuario:contraseña`. |
| `DISCORD_CHUNK_MB` | `20` | Tamaño de fragmento en MB (1-24). `20` es el valor seguro; valores mayores solo funcionan si el servidor permite subidas más grandes. |
| `DISCORD_UPLOADS_PER_WEBHOOK` | `2` | Fragmentos subidos a la vez por webhook (1-4). `2` midió entre 40 y 60 % más rápido que `1`; más valores añaden RAM y riesgo de 429. |
| `DISCORD_UPLOAD_CONCURRENCY` | `0` | Total de fragmentos en vuelo entre todos los webhooks; `0` significa automático (webhooks × `DISCORD_UPLOADS_PER_WEBHOOK`). Cada fragmento en vuelo usa aproximadamente `DISCORD_CHUNK_MB` de RAM. |
| `DISCORD_TIMEOUT` | `120` | Tiempo máximo de una petición a Discord, en segundos. |
| `QUOTA_GB` | `0` | Cuota blanda en GB; `0` significa sin límite. |
| `MAX_UPLOAD_MB` | `0` | Límite por archivo en MB; `0` significa sin límite. |
| `ARCHIVE_MAX_MB` | `4096` | Tamaño máximo de un ZIP generado por la interfaz. |
| `MEDIA_CACHE_MB` | `2048` | Límite de tamaño de las vistas previas HLS en caché en `DATA_DIR/media-cache`; `0` desactiva la preparación en el servidor y usa reproducción directa. |
| `MEDIA_TIMEOUT` | `1800` | Tiempo máximo en segundos para el trabajo de FFmpeg/ffprobe sobre un vídeo. |
| `MEDIA_VIDEO_ENCODER` | `libx264` | Codificador H.264 para las vistas previas HLS: `libx264` (CPU) u `h264_qsv` (Intel Quick Sync). |
| `MEDIA_MAX_HEIGHT` | `1080` | Altura máxima en píxeles de los segmentos de vista previa HLS (mínimo 240). |
| `MEDIA_JOBS` | `2` | Trabajos de segmentos de FFmpeg que pueden ejecutarse a la vez (1-16). |
| `MEDIA_PREFETCH` | `2` | Segmentos precargados por delante de la reproducción en cada petición (0-8). |
| `FFMPEG_BIN` | `ffmpeg` | Binario de FFmpeg usado para las vistas previas HLS. |
| `FFPROBE_BIN` | `ffprobe` | Binario de ffprobe usado para inspeccionar las pistas multimedia. |
| `DISCORD_API` | `https://discord.com/api/v10` | URL base de la API, para proxies compatibles. |
| `DELETE_ORPHANS` | `true` | Borra mensajes de Discord al eliminar archivos; requiere token de bot. |

`MEDIA_VIDEO_ENCODER` solo acepta `libx264` y `h264_qsv`; cualquier otro valor
detiene el arranque con un error. Los segmentos en caché de
`DATA_DIR/media-cache` conservan el codificador con el que se generaron, así que
borra esa carpeta para reconstruir las vistas previas tras cambiar de
codificador.

`QUOTA_GB` y `MAX_UPLOAD_MB` son comprobaciones blandas de DiscDrive; Discord no
las aplica.

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/how-it-works-dark.svg"><img src="assets/readme/sections/how-it-works-light.svg" height="28" align="top" alt=""></picture> Cómo funciona

1. La interfaz (o la CLI) envía un archivo al servidor FastAPI.
2. El servidor lo divide en fragmentos (20 MB por defecto), cifra cada fragmento
   y el nombre de su adjunto, y los sube mediante tus webhooks de Discord. El
   envío navegador→servidor, el troceado y cifrado, y la subida servidor→Discord
   son fases distintas: una vez que el archivo llega al servidor, cerrar o
   recargar la pestaña no detiene el trabajo. Una sola barra de progreso muestra
   esas tres fases con un contador 1/3, 2/3, 3/3, se reinicia en cada una y, al
   recargar, se retoma el trabajo del servidor.
3. SQLite guarda el árbol virtual y una fila por fragmento con su canal, mensaje
   y URL del adjunto.
4. Las descargas se transmiten fragmento a fragmento desde la CDN de Discord y
   se descifran al vuelo. Los rangos HTTP se traducen a los fragmentos
   correspondientes, así que se puede avanzar en vídeos y audio.
5. Para las vistas previas de vídeo, FFmpeg (si está instalado) recodifica el
   archivo en segmentos HLS en caché (vídeo H.264, audio AAC) con una pista de
   audio separada por cada pista de audio y subtítulos WebVTT para los subtítulos
   de texto. `MEDIA_VIDEO_ENCODER` elige entre `libx264` (CPU) y `h264_qsv`
   (Intel Quick Sync). Video.js en el navegador permite cambiar entre pistas; sin
   FFmpeg o con archivos no compatibles la interfaz usa la reproducción directa,
   y la caché se elimina por uso menos reciente cuando supera `MEDIA_CACHE_MB`.
6. Si hay un token de bot configurado, se renuevan las URLs firmadas caducadas,
   se borran los mensajes de Discord al eliminar archivos y la conexión de
   gateway mantiene al bot online. Mientras hay subidas, esa conexión cambia el
   bot a una actividad «Playing …» con la cantidad de subidas activas y su
   progreso, y vuelve a su actividad Watching cuando queda inactivo.

### <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/encryption-dark.svg"><img src="assets/readme/sections/encryption-light.svg" height="22" align="top" alt=""></picture> Cifrado

DiscDrive cifra los bytes de los archivos y los nombres de los adjuntos de
Discord antes de subirlos:

- **Fragmentos.** Cada fragmento se cifra con AES-256-CTR. El rango de contador
  se deriva del ID aleatorio del archivo y del índice del fragmento, así que los
  fragmentos de un mismo archivo nunca reutilizan el flujo de clave. El texto
  cifrado mide exactamente lo mismo que el original y las peticiones HTTP por
  rangos descifran solo la ventana solicitada, por lo que seguir avanzando en
  vídeos y audio funciona.
- **Nombres de adjunto en Discord.** Los nombres subidos son tokens cifrados en
  base64 URL-safe terminados en `.bin` (o `.pNNN.bin` en archivos divididos en
  varios fragmentos), no el nombre original.
- **Archivo de clave.** En el primer arranque DiscDrive crea `discdrive.key`
  junto a la base SQLite (`DATA_DIR`, `./var` por defecto). Contiene una clave
  aleatoria de 32 bytes en base64 URL-safe y se crea con permisos `0600`. El
  archivo está ignorado por git. Haz copia junto con la base de datos: perder
  `discdrive.key` hace irrecuperables los fragmentos remotos existentes, y no
  hay comando de rotación de clave ni de recifrado.
- **Qué se oculta y qué no.** El cifrado ocurre en el servidor antes de subir a
  Discord. Los canales de Discord solo ven fragmentos cifrados y nombres de
  adjunto opacos, pero los archivos viajan del navegador/CLI al servidor en
  claro salvo que uses HTTPS, y los metadatos de SQLite (nombres de archivo,
  carpetas, tamaños, fechas) se guardan sin cifrar. Los fragmentos en claro
  subidos por versiones anteriores al cifrado no son compatibles.
- **Sin autenticación.** AES-CTR no añade etiqueta de integridad: quien pueda
  modificar adjuntos en Discord podría corromper descargas, y DiscDrive no
  verifica que los bytes descifrados estén intactos.

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/layout-dark.svg"><img src="assets/readme/sections/layout-light.svg" height="28" align="top" alt=""></picture> Estructura del proyecto

```
app.py                    entrada para uvicorn y python app.py
assets/readme/            capturas del README e iconos SVG claro/oscuro generados
src/discdrive/
  __main__.py             python -m discdrive
  api.py                  endpoints REST
  apiclient.py            cliente HTTP y rutas para la CLI
  cli.py                  CLI con Rich: up/down/ls/mkdir/mv/rm/search/stats
  config.py               configuración por entorno
  crypto.py               cifrado AES-256-CTR de fragmentos y nombres
  db.py                   esquema y consultas SQLite
  discord.py              subidas por webhook, renovación y borrado con bot
  errors.py               excepciones convertidas a códigos HTTP
  main.py                 aplicación FastAPI, archivos estáticos y errores
  media.py                preparación HLS/WebVTT con FFmpeg y caché de vistas previas
  middleware.py           autenticación Basic y cabeceras de seguridad
  previews.py             conversión de JPEG XL
  storage.py              árbol, fragmentos, streaming y archivos ZIP
  utils.py                nombres, tipos MIME, rangos y formato
  static/                 HTML, tema, CSS y frontend en módulos ES
tests/                    pruebas unitarias y de la API
tools/
  scheme.mjs              tokens de color Material 3 desde la semilla
  make-feature-icon.mjs   generador de iconos del README (Material Symbols + formas M3)
  make-readme-icons.sh    regenera todos los iconos del README
  readme-icons/           glifos originales de Material Symbols Rounded
```

Las entradas del ZIP usan el formato `<carpeta>/<ruta>` y nombres únicos en el
primer nivel si dos elementos seleccionados se llaman igual.

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/limits-dark.svg"><img src="assets/readme/sections/limits-light.svg" height="28" align="top" alt=""></picture> Limitaciones y uso responsable

- **Usa HTTPS con `AUTH`.** HTTP Basic sobre HTTP plano expone la contraseña a
  cualquiera en la red. DiscDrive no termina TLS; usa un proxy inverso.
- **El token de bot importa para almacenamiento a largo plazo.** Las URLs
  firmadas de Discord caducan. Sin `DISCORD_BOT_TOKEN`, los archivos antiguos
  pueden fallar al descargarse y los archivos eliminados dejan sus mensajes. Con
  `DELETE_ORPHANS=true` (por defecto) y un token de bot, DiscDrive pide a Discord
  que borre esos mensajes.
- **Discord no es un destino de copia de seguridad.** Discord puede eliminar
  contenido, cambiar límites de peticiones o cerrar cuentas. Mantén otra copia de
  lo importante. No uses DiscDrive para contenido ilegal ni para evadir los
  términos de Discord.
- **Fragmentos cifrados, sin autenticación.** Los fragmentos y los nombres de
  adjunto en Discord se cifran con AES-256-CTR usando `discdrive.key`, ocultando
  su contenido y sus nombres en los canales. El modo no añade etiqueta de
  integridad, así que quien pueda modificar adjuntos del canal podría corromper
  descargas. Perder `discdrive.key` hace irrecuperables los fragmentos remotos
  existentes.
- **Las URLs de webhook son secretos.** Quien tenga una URL de webhook puede
  publicar en ese canal. Trátalas como contraseñas y no subas `.env` al
  repositorio.
- **La interfaz carga recursos desde CDNs.** Google Fonts, Material Symbols y
  Video.js 10 vienen de jsDelivr/Google Fonts. Si necesitas un despliegue
  sin Internet, aloja esos recursos y actualiza `static/index.html` y el CSP
  de `middleware.py`.
- **Las vistas previas de vídeo usan disco local y capacidad de proceso.**
  FFmpeg lee el archivo, lo codifica a HLS en `DATA_DIR/media-cache` y elimina
  el archivo después. La primera vista previa de un vídeo grande puede tardar, y
  la caché se limita con `MEDIA_CACHE_MB`.
- **No es un servicio de Internet.** No hay cuentas, permisos por usuario ni
  registro de auditoría. Úsalo en una red de confianza o detrás de un proxy con
  autenticación.
- **Límites blandos.** La cuota y el límite por archivo los comprueba DiscDrive,
  no Discord. Varias subidas simultáneas pueden superar la cuota brevemente.
- **Los ZIP son temporales.** Se escriben en `DATA_DIR/tmp` y se eliminan tras la
  respuesta. Las selecciones grandes necesitan espacio libre en disco local y
  pueden tardar porque cada fragmento se descarga de Discord.

## Aviso de IA

Este proyecto fue creado mediante "vibe coding" con ayuda de herramientas de inteligencia artificial generativa (modelos de lenguaje / agentes de programación). El código puede contener errores, ineficiencias o problemas de seguridad y no ha sido auditado profesionalmente. Revisa el código antes de ejecutarlo y úsalo bajo tu propia responsabilidad.

## Descargo de responsabilidad

Esta herramienta se proporciona únicamente con fines personales, educativos y de investigación. El autor no apoya ni fomenta la infracción de derechos de autor, el incumplimiento de los Términos de Servicio de ningún sitio o plataforma, el acceso no autorizado a sistemas o datos, ni ninguna actividad ilegal. Eres el único responsable del uso que le des a este software y de cumplir las leyes aplicables y los términos de cualquier servicio con el que interactúes. Úsala solo con contenido, cuentas y sistemas que sean tuyos o para los que tengas permiso explícito. El software se entrega "tal cual", sin garantía de ningún tipo, y el autor no se hace responsable por mal uso ni por daños.

## Estado

Proyecto personal / experimental. Sin garantías. Sin soporte.

## <picture><source media="(prefers-color-scheme: dark)" srcset="assets/readme/sections/license-dark.svg"><img src="assets/readme/sections/license-light.svg" height="28" align="top" alt=""></picture> Licencia

MIT. Consulta [LICENSE](LICENSE). Los iconos del README usan glifos de Material
Symbols Rounded (Apache-2.0); consulta
[assets/readme/LICENSE-material-symbols.txt](assets/readme/LICENSE-material-symbols.txt).
