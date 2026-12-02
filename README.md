# ODS Defenders — servidor propio

Este repositorio contiene el juego ODS Defenders junto con un backend Python y una base de datos SQLite para registro, inicio de sesión y clasificación.

## Descarga del proyecto

Descarga el paquete completo desde [ods-defenders-servidor.zip](./ods-defenders-servidor.zip) y descomprímelo.

## Requisitos
- Python 3.10 o posterior.
- No requiere claves de Supabase ni servicios externos para ejecutarse localmente.

## Arranque en Windows
1. Descomprime el ZIP.
2. Instala Python 3.10 o posterior.
3. Ejecuta `Iniciar-ODS-Defenders.bat`.
4. Abre http://localhost:8080 y crea una cuenta.

## Arranque en macOS / Linux
```bash
chmod +x iniciar-ods-defenders.sh
./iniciar-ods-defenders.sh
```

Después abre http://localhost:8080.

## Almacenamiento y despliegue
Los datos locales se guardan en `data/ods_defenders.sqlite3`. Para compartir cuentas y ranking por Internet, despliega el servidor en un hosting Python con disco persistente y HTTPS. Consulta el README incluido dentro del ZIP para los detalles.

La versión local no equivale a un servidor público ya desplegado.
