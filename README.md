# ODS Defenders — servidor propio y cuentas desde cero

Esta versión ya no depende de Supabase ni de claves externas. Incluye un backend HTTP en Python y una base de datos SQLite persistente. El mismo servidor entrega la web y atiende las API de registro, inicio/cierre de sesión, partidas, medallas y clasificación. Al arrancarlo en tu ordenador, los datos quedan guardados en ese ordenador; para compartir las cuentas entre distintos dispositivos desde Internet, sigue la sección de publicación al final.

**[Descargar el proyecto completo (ZIP)](https://github.com/Ja-Ume/ods-defenders/raw/refs/heads/main/ods-defenders-servidor.zip)**


## Inicio rápido (Windows)

1. Descomprime toda la carpeta del juego.
2. Instala Python 3.10 o posterior desde https://www.python.org/downloads/ (marca “Add Python to PATH”).
3. Haz doble clic en `Iniciar-ODS-Defenders.bat`.
4. Se abrirá `http://localhost:8080`. Mantén abierta la ventana negra mientras juegas.
5. En la pantalla inicial pulsa **Crear una cuenta nueva**, escribe un usuario (3–20 letras, números o `_`) y una contraseña de 8–128 caracteres.

## Inicio rápido (macOS / Linux)

Desde esta carpeta ejecuta:

```bash
chmod +x iniciar-ods-defenders.sh
./iniciar-ods-defenders.sh
```

Después abre `http://localhost:8080`.

También se puede arrancar manualmente con:

```bash
python3 server.py --host 127.0.0.1 --port 8080
```

## Datos guardados

La base de datos se crea automáticamente en `data/ods_defenders.sqlite3`. No tienes que crear tablas ni configurar una cuenta externa. Incluye:

- Identidades únicas de jugador (nombre sin distinción entre mayúsculas/minúsculas).
- Hash de contraseña con salt individual usando `scrypt`; nunca se guarda la contraseña en texto plano.
- Sesiones de acceso aleatorias con vencimiento a los 30 días; el servidor guarda el hash del token.
- Puntos acumulados, medallas y fecha de última actualización.
- Historial de partidas, dificultad, modo y rondas registradas.
- Ranking por puntuación, con la posición propia aunque no esté en el top 50.

Para hacer una copia de seguridad, detén el servidor y copia la carpeta `data/`.

## API incorporada

`GET /api/health`, `POST /api/register`, `POST /api/login`, `POST /api/logout`, `GET /api/me`, `POST /api/matches/start`, `POST /api/matches/round`, `POST /api/matches/finish`, `POST /api/medals` y `GET /api/leaderboard`.

Las partidas se crean en el servidor. El cliente no envía un total de puntos: el servidor los calcula en función de las rondas registradas, el modo y la dificultad. Sandbox sigue sin puntuar. Las contraseñas y las sesiones no se escriben en los registros del servidor. No hay recuperación por email en esta versión porque el registro solo solicita usuario y contraseña; el jugador debe conservar su contraseña.

## Acceso desde otros dispositivos / publicación en Internet

Por defecto el servidor escucha únicamente en `127.0.0.1` (solo este ordenador). Para permitir dispositivos de la misma red local se puede arrancar con `python3 server.py --host 0.0.0.0 --port 8080` y abrir desde el otro dispositivo `http://IP-LOCAL-DEL-ORDENADOR:8080`.

**Para que sea un ranking mundial accesible por Internet, este servidor debe desplegarse en un hosting Python con almacenamiento persistente y HTTPS.** En ese hosting configura `ODS_DB_PATH` apuntando a un disco persistente (por ejemplo `/var/data/ods_defenders.sqlite3`) y ejecuta `python server.py --host 0.0.0.0 --port $PORT`. No publiques el servidor directamente por HTTP en Internet: usa HTTPS mediante el proxy del hosting. El ZIP incluye el código y puede desplegarse, pero no se ha creado una cuenta de hosting ni se ha publicado una URL pública porque eso requiere acceso a una cuenta externa.

## Seguridad y límites de las puntuaciones

El registro valida el nombre, evita duplicados, limita intentos y almacena contraseñas con `scrypt`. Los tokens son aleatorios y se guardan en la base de datos como hash. Las operaciones de puntuación requieren una sesión autenticada; el servidor registra rondas en orden y calcula los puntos. Esto evita que el cliente envíe directamente cualquier total de puntos.

Como el motor tower-defense se ejecuta en el navegador, un atacante avanzado todavía podría automatizar las llamadas de registro de rondas. Para una competición con premios o seguridad anti-trampas estricta sería necesario trasladar la simulación de la partida a un servidor autoritativo. No se afirma que la validación actual sea infalible.

## Resolución de problemas

- Si el puerto 8080 está ocupado, usa `python server.py --port 8081` y abre `http://localhost:8081`.
- Si el navegador no conecta, comprueba que la ventana del servidor siga abierta.
- No abras `index.html` con doble clic (`file://`): entra siempre mediante la dirección `http://localhost:8080`.
- La base de datos se crea sola al arrancar por primera vez.
