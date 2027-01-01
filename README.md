# Rifa Lorencita

Aplicación para la rifa del 000 al 999. Nuxt muestra las boletas y distingue las disponibles, reservadas y vendidas; las personas pueden seleccionarlas y enviar una solicitud con sus datos y un comprobante opcional. Django administra las solicitudes, registros y comprobantes. La API pública de consulta entrega únicamente número y estado.

## Desarrollo con Docker

Necesitas Docker y Docker Compose. Desde la raíz:

```bash
docker compose up --build -d
docker compose exec backend python manage.py createsuperuser
```

Abre http://localhost:3001 para ver las boletas y http://localhost:3001/admin/ para iniciar sesión. Las migraciones crean automáticamente las 1.000 boletas disponibles. En el panel, entra en «Personas» y agrega a cada comprador con su nombre y teléfono o usuario de WhatsApp. En el mismo formulario puedes seleccionar una o varias boletas disponibles y subir comprobantes (JPG, PNG o PDF de hasta 5 MB cada uno). Las nuevas selecciones quedan compradas; puedes agregar más boletas y comprobantes después. Al retirar un número de la selección, vuelve a estar disponible. Desde «Boletas» puedes consultar o cambiar individualmente el estado a disponible, reservada o comprada; una boleta reservada o comprada debe tener persona asignada. Los comprobantes son opcionales y solo se descargan desde el panel privado.

Para detener los servicios: `docker compose down`. Los datos de desarrollo permanecen en el volumen `django_dev_data`. Al cambiar dependencias o archivos que no están montados, reconstruye con `docker compose up --build -d`.

## Producción en la VPS

La aplicación usa imágenes separadas para Nuxt y Django. En esta VPS, `compose.traefik.yaml` utiliza el Traefik existente mediante la red externa `platform-infra_edge`; no abre puertos ni modifica los demás servicios. El archivo alternativo `compose.prod.yaml` usa Caddy y solo sirve en una instalación donde estén libres los puertos 80 y 443.

### Antes de iniciar

- En DNS, apunta un registro `A` para `rifalorenza.io` a la IPv4 pública de la VPS y configura `www` como `CNAME` hacia `rifalorenza.io`. Configura registros `AAAA` solo si la VPS tiene IPv6 accesible. Traefik redirige `www.rifalorenza.io` a `https://rifalorenza.io`, conservando la ruta y los parámetros.
- Instala Docker, Docker Compose y Git en la VPS. Asegúrate de que Traefik ya esté conectado a `platform-infra_edge`, que el proveedor Docker esté habilitado y que los puertos TCP 80 y 443 estén permitidos en el cortafuegos y en el proveedor de la VPS. Esta configuración espera los entrypoints `web` y `websecure` y el resolvedor `letsencrypt`.
- Copia el proyecto a la VPS, por ejemplo clonando su repositorio privado. Copia `.env.example` a `.env` y edítalo: escribe el dominio real sin `https://` en `APP_DOMAIN`, una clave única y larga en `DJANGO_SECRET_KEY` y, si cambia, el número de WhatsApp con indicativo de país. Puedes generar la clave con `openssl rand -hex 48`. Nunca subas `.env` a Git.

### Iniciar y actualizar

Desde la raíz del proyecto en la VPS:

```bash
docker compose -f compose.traefik.yaml up --build -d
docker compose -f compose.traefik.yaml exec backend python manage.py createsuperuser
```

El segundo comando solo se necesita una vez para crear tu usuario privado. Usa una contraseña larga y única, mantén actualizados el sistema y Docker, y restringe el acceso SSH de la VPS. Las migraciones se aplican al iniciar Django. Si el DNS, los entrypoints y el resolvedor están correctamente configurados, el Traefik existente solicita y renueva certificados HTTPS para ambos nombres y redirige HTTP a HTTPS. No detengas ni reemplaces el Traefik compartido. Abre `https://tu-dominio` y el panel privado en `https://tu-dominio/admin/`.

Para actualizar el código después de obtener los cambios de Git, vuelve a ejecutar `docker compose -f compose.traefik.yaml up --build -d`. Para ver registros usa `docker compose -f compose.traefik.yaml logs -f`; para detener solo los servicios de la rifa usa `docker compose -f compose.traefik.yaml down`. Desarrollo y producción comparten el nombre de proyecto predeterminado: detén uno antes de iniciar el otro, o utiliza nombres de proyecto diferentes.

### Publicación y despliegue con GitHub Actions

El flujo de `.github/workflows/deploy.yml` se ejecuta en cada cambio de `main`, en solicitudes de cambios y manualmente. Primero comprueba las migraciones, ejecuta las pruebas de Django y verifica y construye Nuxt. En `main`, si todo pasa, publica imágenes para `linux/amd64` y `linux/arm64` en GitHub Container Registry (GHCR), con la etiqueta del commit y `latest`. Las solicitudes de cambios solo ejecutan comprobaciones. El despliegue no está activado hasta completar la configuración siguiente.

1. Prepara la VPS: configura el DNS y los puertos 80/443 como se indica arriba, instala Docker y Docker Compose (versión 2.20 o posterior), y crea una carpeta persistente, por ejemplo `/opt/rifa-lorencita`, propiedad del usuario de despliegue. Copia `.env.example` allí como `.env` y configura `APP_DOMAIN`, `DJANGO_SECRET_KEY` y `WHATSAPP_NUMBER`. El usuario SSH necesita permisos para ejecutar Docker; pertenecer al grupo `docker` equivale a disponer de acceso de administrador al servidor. Usa una cuenta y una clave dedicadas para este despliegue.
2. Sube estos cambios a `main` con `DEPLOY_ENABLED` todavía sin configurar y espera a que Actions publique las imágenes. GHCR crea los paquetes privados por defecto. Después, autoriza en la VPS la descarga de ambos paquetes: usa un token **classic** con permiso `read:packages` y acceso a los paquetes. Para evitar guardarlo en el historial, ejecuta `read -rs GHCR_TOKEN`, pega el token y pulsa Enter; después ejecuta `printf '%s' "$GHCR_TOKEN" | docker login ghcr.io -u TU_USUARIO --password-stdin` y finalmente `unset GHCR_TOKEN`. Si haces públicos los dos paquetes, el inicio de sesión no es necesario. La autenticación debe estar disponible para el mismo usuario que ejecuta Docker por SSH. [Documentación de GitHub sobre GHCR](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).
3. En GitHub, abre **Settings → Secrets and variables → Actions** del repositorio. Agrega estos secretos: `VPS_HOST` (dominio o IPv4), `VPS_USER`, `VPS_SSH_KEY` (clave privada SSH dedicada) y `VPS_KNOWN_HOSTS` (línea completa de `known_hosts` del servidor, incluida la forma `[host]:puerto` si no es el puerto 22). Obtén y verifica la huella de la clave del servidor por un canal confiable antes de guardarla; no aceptes una clave sin verificarla.
4. En la pestaña **Variables**, configura `DEPLOY_ENABLED` como `true`. Opcionalmente configura `DEPLOY_PATH` con la ruta absoluta de la carpeta de la VPS y `VPS_PORT` si SSH no usa el puerto 22. Si no los defines, se usan `/opt/rifa-lorencita` y `22`.
5. Sube estos cambios a `main` o ejecuta el flujo manualmente desde **Actions**. Cada ejecución que pase las comprobaciones descargará exactamente las dos imágenes del commit, actualizará los contenedores y aplicará las migraciones. La VPS necesita conexión a GHCR y acceso SSH desde los ejecutores de GitHub. Las imágenes y la carpeta `.env` no incluyen el Excel, la base ni los comprobantes.

La web, las solicitudes a la API y el administrador usan el dominio principal `https://rifalorenza.io`; las cookies de sesión y CSRF son seguras en producción. El límite de solicitudes agrupa a los visitantes por IP; establece `TRAEFIK_TRUST_CLIENT_IP=true` en `.env` solo después de comprobar que Traefik elimina cabeceras de cliente falsificadas y que sus opciones de `forwardedHeaders` no confían en clientes arbitrarios. Con el valor predeterminado `false`, el límite puede agrupar a todos los visitantes tras el proxy. El flujo copia `compose.traefik.yaml` a la carpeta de despliegue y guarda las etiquetas activas en `.images.env`; no elimina los volúmenes. Para consultar los contenedores o registros en la VPS, usa la misma carpeta y los dos archivos de entorno:

```bash
docker compose --env-file .env --env-file .images.env -f compose.traefik.yaml ps
docker compose --env-file .env --env-file .images.env -f compose.traefik.yaml logs -f
```

La primera vez crea el usuario administrador con `docker compose --env-file .env --env-file .images.env -f compose.traefik.yaml exec backend python manage.py createsuperuser`. Para una instalación ya existente, usa la **misma carpeta y nombre de proyecto Compose** para conservar el volumen anterior; antes verifica el nombre del volumen y realiza una copia de seguridad. Una migración o despliegue fallido requiere revisar los registros y puede necesitar restauración manual: no hay reversión automática de base de datos. Mantén copias verificadas antes de desplegar cambios incompatibles.

### Datos y copias de seguridad

La base SQLite y los comprobantes viven en el volumen Docker `django_prod_data`, separado del código y los contenedores. Los certificados pertenecen al Traefik existente y deben respaldarse con la infraestructura que lo administra. **Haz copias periódicas y comprueba que puedes restaurarlas**, incluyendo la base y los comprobantes. Para una copia consistente de SQLite, detén los servicios antes de copiar el volumen. No ejecutes `docker compose down -v` si quieres conservar los datos.

La base de producción es independiente de la base local y empieza vacía. El Excel de compradores se excluye de Git y de las imágenes: transfiérelo de forma segura a tu equipo y súbelo desde **Personas → Importar Excel** en el administrador de producción. Los comprobantes existentes no están incluidos en el Excel y deben respaldarse o transferirse por separado.

Traefik limita las peticiones HTTP de la aplicación a 6 MiB y proporciona HTTPS. Django exige protección CSRF para las reservas y limita por dirección IP a 10 intentos por ventana de 15 minutos tanto para solicitudes como para el inicio de sesión, por separado. El límite se comparte entre los procesos y puede afectar a personas que comparten conexión. Una solicitud todavía puede reservar muchas boletas: supervisa las reservas pendientes y considera una verificación antibots antes de anunciar la web.

La auditoría de npm del 31 de diciembre de 2026 aún informa 11 avisos moderados y uno alto en dependencias transitivas. El aviso alto corresponde a `tar`, usado durante la construcción y no incluido como dependencia en la imagen de ejecución verificada. Revisa las actualizaciones y los avisos antes de publicar; no se ha forzado una versión incompatible para ocultarlos.

## Comprobaciones

Con el entorno de desarrollo levantado:

```bash
docker compose exec backend python manage.py test
docker compose exec frontend npm run typecheck
docker compose exec frontend npm run build
```

El backend usa Django, Channels y Uvicorn, con Django Unfold para el panel, SQLite y WhiteNoise. Redis transporta avisos de actualización entre procesos. El frontend usa Nuxt, TypeScript, Tailwind CSS y DaisyUI, con VeeValidate y Yup disponibles para formularios y validación. La página pública permite solicitar boletas. Al enviar el formulario quedan reservadas y se abre la opción de enviar un mensaje preparado por WhatsApp al número configurado. El mensaje solo se envía cuando el visitante confirma en WhatsApp; los archivos no se adjuntan automáticamente. Las reservas no vencen automáticamente: revísalas desde el panel.


## Solicitudes y aprobación

La persona selecciona números disponibles, introduce nombre y contacto y puede adjuntar un comprobante. El servidor reserva todos los números seleccionados en una sola operación y rechaza la solicitud completa si alguno ya está ocupado. Después se ofrece un enlace de WhatsApp con el mensaje preparado para el número `573225928238`; puede modificarse con la variable `NUXT_PUBLIC_WHATSAPP_NUMBER` del servicio frontend y reiniciando el contenedor. El enlace abre WhatsApp, no envía mensajes automáticamente ni adjunta archivos.

En el panel, entra en **Solicitudes**, revisa la persona y el comprobante, selecciona la solicitud y elige la acción **Aprobar solicitudes seleccionadas** o **Rechazar solicitudes seleccionadas y liberar boletas**. Aprobar marca los números como comprados; rechazar los libera. El listado muestra «Enviado con solicitud» cuando el comprador adjuntó un comprobante al formulario y «Archivo en ficha de persona» cuando hay un comprobante asociado a esa persona. Puedes filtrar por el primero. Si el comprobante llega por WhatsApp, puedes añadirlo desde la ficha de la persona antes de aprobar; esto no cambia el indicador de envío con la solicitud. Las solicitudes sin resolver conservan su reserva hasta que se procesen.

Para revisar o adjuntar un comprobante, abre la solicitud en el administrador: allí aparecen los enlaces a los archivos de la persona y el campo **Añadir comprobante**. Después de seleccionar un PDF, JPG o PNG, pulsa **Guardar**. El archivo también queda en la ficha de la persona; añadirlo no aprueba la solicitud ni cambia el indicador de envío por el comprador. Los enlaces requieren permisos y abren el archivo en una pestaña nueva.

La recepción de solicitudes es pública. Los comprobantes se limitan a 5 MB y su descarga requiere acceso autorizado al panel. La firma del archivo se revisa tanto en el formulario público como en el administrador; esa comprobación no reemplaza un antivirus.

Si un número deja de estar disponible antes de guardar, el formulario público indica cuáles son y permite retirarlos o buscar otros conservando los datos y el comprobante seleccionados. En el panel de administración también se indican los números ocupados y se conservan el nombre, el contacto y las demás boletas seleccionadas; si se había elegido un comprobante, el navegador exige seleccionarlo nuevamente después de un error de validación.

## Disponibilidad en tiempo real

La página abre un WebSocket en `/ws/boletas/`. Cuando se reserva, aprueba, rechaza, modifica o importa una boleta, Django confirma la transacción y envía por Channels y Redis un aviso sin datos personales. El navegador vuelve a consultar la API para actualizar la cuadrícula y el porcentaje; si alguna selección se ocupó, la señala sin borrar los datos del formulario. Al volver a conectarse se actualiza de nuevo y, si Redis o el WebSocket fallan, se sigue consultando cada 30 segundos. La validación al reservar en la base de datos sigue siendo la que evita ventas simultáneas.

El Compose de producción crea un Redis exclusivo para la rifa en la red interna; no publica su puerto y solo almacena avisos temporales. Los compradores y comprobantes siguen en el volumen de Django. Traefik envía solo `/ws/boletas/` al backend ASGI; las demás rutas públicas siguen pasando por Nuxt. El Compose de desarrollo expone el WebSocket únicamente en `127.0.0.1:8001`. Si el puerto está ocupado, cambia el mapeo y `NUXT_PUBLIC_WEBSOCKET_URL` en `compose.yaml`.

## Elegir números al azar

La herramienta está disponible para usuarios de administración con permiso para modificar boletas. Inicia sesión en `/admin/` y abre la página principal en el mismo navegador para verla en el frontend: indica la cantidad y pulsa «Elegir números». También aparece en el formulario de una persona en el panel de Django. Los números aleatorios se suman a la selección existente y se escogen de las boletas disponibles en ese momento. Elegirlos no los reserva; deben guardarse o enviarse mediante el proceso habitual, que vuelve a comprobar la disponibilidad.

## Categoría para los premios

En **Personas**, la categoría se calcula según las boletas compradas asociadas a cada registro: con una o dos, «Premio principal»; con tres o más, «Tres premios»; sin compras aprobadas, «Sin compra aprobada». Las reservas no cuentan hasta que se aprueben. El listado permite filtrar por categoría y la ficha muestra el número de compras y la categoría actual.

Cada solicitud pública crea una ficha de persona independiente, incluso si el comprador ya había enviado otra. Para que el cálculo acumule compras de una misma persona, revisa los registros y asigna las boletas aprobadas a una misma ficha desde **Boletas**. Los comprobantes y solicitudes permanecen vinculados a su ficha original.

## Importar compras en Excel

En el panel de Django, entra en **Personas → Importar Excel** y sube un archivo `.xlsx` de máximo 1 MB. Debe tener las columnas `nombre`, `contacto` y `boleta`, con una boleta por fila; repite nombre y contacto cuando la persona tenga varias. Usa texto para el contacto y números entre 000 y 999 para las boletas. El importador marca las boletas como compradas, detecta conflictos y no guarda nada si hay errores. Repetir el mismo archivo no duplica las compras.

En **Personas → Exportar compras a Excel** puedes descargar las compras aprobadas de ese ambiente con el mismo formato para importarlas en otro. Se exportan todas las compras, independientemente de los filtros de la lista; las reservas, solicitudes y archivos de comprobantes no se incluyen. La importación verifica que las boletas estén disponibles o ya correspondan a la misma persona. Si hay datos incompatibles con el importador, la exportación informa el problema para corregirlo antes de descargar.

Los archivos privados de compradores se guardan fuera de Git y de las imágenes Docker; consérvalos de forma segura. No se incorpora ninguna compra personal automáticamente al crear una base nueva: importa el Excel desde el administrador.
