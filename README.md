# Raíces Familiares

Aplicación web instalable (PWA) de genealogía: varios árboles y familias, fichas con fotos, videos y actas, importación y exportación GEDCOM, candidatos de parentesco, libro formal en PDF y Word, y constancias.
Funciona en Android, iPhone, iPad, Windows, Mac y Linux desde el navegador, y se instala como app.

## Cómo está armado
- `web/`: la aplicación (HTML, service worker y manifiesto para instalarla).
- `server/`: servidor FastAPI. Guarda datos en SQLite (pruebas) o Postgres (producción) y archivos en la base de datos o en almacenamiento S3.
- `render.yaml`: despliegue automático en Render en cada `git push`.
- `streamlit_app/`: página de Streamlit que abre la aplicación.
- `.github/workflows/`: pruebas automáticas y respaldo semanal.

## Pasos (cada cuenta la crea usted; yo no puedo registrarme ni aceptar condiciones por usted)

### 1. GitHub
1. Cree un repositorio **privado** (sus datos familiares no deben ser públicos).
2. Suba esta carpeta: `git init && git add . && git commit -m "Raíces Familiares" && git branch -M main && git remote add origin <URL> && git push -u origin main`, o use “Upload files” en la web de GitHub.

### 2. Base de datos gratuita (obligatoria en Render)
Render borra el disco de los servicios gratuitos al reiniciar, por eso los datos van en una base externa.
- **Neon** (recomendada): cree un proyecto, copie la cadena de conexión (`postgresql://…?sslmode=require`).
- No use Supabase gratis para esto: pausa el proyecto tras una semana sin uso. Neon no se pausa: suspende el cómputo a los 5 minutos sin uso y despierta solo con la primera consulta, sin perder datos.
- Evite también la base Postgres gratuita de Render: caduca a los 30 días.

### 3. Render
1. En render.com: New → Blueprint → elija su repositorio. Lee `render.yaml`.
2. Escriba `APP_PASSWORD` (edición), `VIEW_PASSWORD` (solo lectura, opcional) y `DATABASE_URL`.
3. Al terminar tendrá una dirección `https://…onrender.com`. Cada `git push` redespliega solo.
El servidor se niega a arrancar sin `APP_PASSWORD` o sin `DATABASE_URL`, para que no deje su árbol abierto ni pierda datos.

### 3b. Que no se duerma nunca (UptimeRobot, gratis)
Render duerme el servicio tras 15 minutos sin visitas. Para mantenerlo despierto:
1. Cree una cuenta en uptimerobot.com (plan gratuito: 50 monitores, revisión cada 5 minutos).
2. New monitor → HTTP(s) → URL `https://su-app.onrender.com/api/health` → intervalo 5 minutos.
Eso mantiene despierto el servidor y toca la base de datos en cada revisión. Un servicio activo las 24 horas usa unas 744 de las 750 horas gratuitas de Render al mes, así que alcanza para un solo servicio. El servidor además se llama a sí mismo cada 10 minutos como refuerzo.
Es gratis, no una garantía: Render puede reiniciar el servicio cuando quiera y no hay respaldo de disponibilidad. Los datos no se pierden porque viven en Neon, y el respaldo semanal los copia.

### 4. Fotos y videos en almacenamiento aparte (opcional)
Sin configurar nada, los archivos se guardan en la base de datos (límite de 1 GB en Neon). Para más espacio use almacenamiento S3: Cloudflare R2 o Backblaze B2. Defina `S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY_ID` y `S3_SECRET_ACCESS_KEY` en Render.

### 5. Streamlit (opcional)
En share.streamlit.io: New app → su repositorio → archivo `streamlit_app/streamlit_app.py`. En Secrets: `APP_URL = "https://su-app.onrender.com"`. La página abre la aplicación y comprueba el servidor. Para instalar la app en el celular, use la dirección de Render, no la de Streamlit.

### 6. Instalar en cada equipo
- Android: Chrome → menú ⋮ → Instalar aplicación.
- iPhone y iPad: Safari → Compartir → Agregar a pantalla de inicio.
- Windows, Mac, Linux: Chrome o Edge → icono de instalar en la barra de direcciones.
Para publicar en Google Play o Microsoft Store puede usar PWABuilder.com con su dirección de Render. La App Store de Apple exige cuenta de desarrollador de pago.

### 7. IA (opcional, de pago por uso)
Con `ANTHROPIC_API_KEY` se activan: leer actas escaneadas, investigar en la web, redactar biografías y proponer prólogo. Sin la clave, esos botones no aparecen y el resto funciona igual. La clave queda en el servidor.

### 8. Traer árboles desde un enlace
En Importar y exportar → “Traer desde un enlace” pegue:
- Un perfil de **WikiTree** (`https://www.wikitree.com/wiki/Apellido-123`): trae hasta 4 generaciones de ancestros y descendientes públicos con sus fuentes. Es la única fuente genealógica con API abierta y gratuita que se integró.
- Un enlace a un archivo `.ged`.
- Una página pública: si tiene datos de personas en formato estructurado (JSON-LD) los lee; si no, y hay `ANTHROPIC_API_KEY`, la IA extrae las personas del texto.
Siempre sale una vista previa antes de guardar, y puede elegir un árbol existente o crear uno nuevo.

**MyHeritage, Ancestry, FamilySearch, 23andMe y similares** exigen iniciar sesión y no se pueden leer desde un servidor; el sistema no intenta saltarse esas puertas. Para migrar un árbol de allí: en su cuenta, exporte GEDCOM (MyHeritage: Árboles → Exportar a GEDCOM; Ancestry y FamilySearch tienen opciones equivalentes) y súbalo en “Traer un árbol”.

### 9. Búsqueda automática
Cada 24 horas (`AUTO_ENRICH_HOURS`, 0 la apaga) el servidor revisa en WikiTree a ocho personas fallecidas por vuelta, las que llevan más tiempo sin revisar. Las coincidencias por nombre y año se guardan en **Candidatos** con su fuente: la misma persona (botón “Completar la ficha”) y, si falta, su padre y su madre. Nunca cambia el árbol sin que usted lo apruebe. También puede pulsar “Buscar ahora”. La búsqueda por apellido con IA y web sigue siendo manual y de pago por uso.

### 10. Respaldo
Botón “Descargar respaldo” en la pestaña Instalar en mis equipos. El flujo `backup.yml` lo hace cada semana si crea los secretos `APP_URL` y `APP_PASSWORD` (solo con repositorio privado).

## Límites de los planes gratuitos (consultados el 17-18 dic 2026)
| Servicio | Gratis | Tenga en cuenta |
|---|---|---|
| [Render](https://render.com/docs/free) | 750 h/mes | Se duerme tras 15 min sin uso y tarda cerca de 1 min en despertar; disco no persistente |
| [Neon](https://neon.com/docs/introduction/free-plan) | 1 GB por proyecto, 100 CU-h/mes | Se suspende a los 5 min sin uso |
| [Supabase](https://supabase.com/pricing) | 500 MB base, 1 GB archivos, 50 MB por archivo | Pausa el proyecto tras 1 semana sin uso |
| [Cloudflare R2](https://www.cloudflare.com/r2/) | 10 GB, sin cargo de salida | Su página indica que no pide tarjeta; confírmelo al registrarse |

## Pruebas locales
```
pip install -r requirements.txt pytest
python -m pytest -q tests
APP_PASSWORD=prueba uvicorn server.main:app --port 8000   # http://localhost:8000
```

## Estado de verificación
Probado: la API y el importador (15 pruebas, SQLite, con protección contra acceso a direcciones internas), la aplicación contra el servidor (inicio de sesión, guardado, recarga, subida de foto), el libro en PDF y Word.
No probado: la conexión real con la API de WikiTree (solo contra respuestas simuladas, porque la documentación publicada no detalla todos los campos; si cambia su formato, ajuste `server/importer.py`), despliegue real en Render, Postgres de Neon o Supabase, almacenamiento S3, Streamlit Cloud, instalación en dispositivos reales y el asistente de IA.
La aplicación no funciona sin conexión para escribir. Sin internet muestra la última copia de los datos, solo para lectura.
