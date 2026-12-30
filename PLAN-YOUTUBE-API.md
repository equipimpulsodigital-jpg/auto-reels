# Migración de YouTube a su API propia (estado)

Objetivo: los cinco canales publican en YouTube sin Upload-Post. Instagram y TikTok quedan
aparcados (Joan, 29 dic 18:09 y 18:44). Nada de pagos.

## Hecho (local, sin subir al repo)

- `reels/yt_api.py` (nuevo): refresh token por canal -> access token; subida reanudable
  (`uploadType=resumable`, `part=snippet,status`); programación con `status.publishAt` +
  `privacyStatus=private` (requisito de la API, comprobado en la doc el 29 dic);
  `containsSyntheticMedia` cuando `label_as_ai`; miniatura con `thumbnails.set`;
  lista de reproducción opcional; `views()` con `videos.list` para el resumen diario.
- `reels/publish.py`: `publish()` manda YouTube directo si `yt_api.configured(cfg)` y deja el
  resto de redes en Upload-Post; si el canal es solo YouTube no llama a Upload-Post.
  `publish_youtube()` (recopilaciones) también va directo.
- `config.yaml`: los cinco canales pasan a `platforms: [youtube]`.
- Probado en local con mocks: canal solo YouTube (programado y ya) y canal mixto.

## Nombres de secretos en GitHub

- `YT_CLIENT_ID`, `YT_CLIENT_SECRET`
- `YT_REFRESH_BIEN_CONTADAS`, `YT_REFRESH_ELANECDOTARIO`, `YT_REFRESH_CONEXIONCONCHISPA`,
  `YT_REFRESH_LACABEZAPORDENTRO`, `YT_REFRESH_YSICIENCIA`
  (nombre = `YT_REFRESH_` + nombre del canal en mayúsculas)

## Pendiente

1. GitHub: enlace de vault enviado a Main el 29 dic 18:45 (usuario + contraseña de la cuenta
   dueña de equipimpulsodigital-jpg). Sin eso no se sube nada.
2. Google Cloud: proyecto en una cuenta de marca (biencontadas14@gmail.com, decisión de Main),
   YouTube Data API v3, pantalla de consentimiento publicada en producción, cliente OAuth web.
   Redirect URI: probar primero una URL de GitHub Pages del propio repo; si Google exige dominio
   verificado, usar motordigital.cat (DNS por DonDominio, lo puedo hacer yo).
3. Autorizar los cinco canales (contraseñas en el vault) y guardar los refresh tokens como secretos.
4. Workflow: pasar los secretos nuevos al paso «Generar y publicar» y a `--stats`.
5. Revisar `reels/health.py`: hoy mira `state.json`, no Upload-Post, así que debería seguir bien;
   confirmar que el pipeline apunta las franjas programadas en `state.json` al publicar en YouTube.
6. Prueba real: un vídeo programado en un canal, comprobando que aparece en YouTube a su hora.

## Cuidado

- Los pasos previos del workflow que llaman a Upload-Post (`--status`, `--retry`, `--stats`,
  `--unlabel`, `--autodm`, `--accounts`) pasaron sin error en la ejecución #334 aunque las
  subidas estén pausadas; no se tocan hasta ver el primer run nuevo.
- Nada de publicar de más: el volumen es el de siempre (5 franjas por canal).

## Estado Google Cloud (29 dic 18:56)

- Proyecto: `auto-reels-publisher-519217`, cuenta biencontadas14@gmail.com, sin organización.
- YouTube Data API v3: **habilitada**.
- Google Auth Platform: configurada. App "auto-reels", tipo de usuario **External**, correo de
  asistencia y de contacto biencontadas14@gmail.com.
- Cliente OAuth web nº2 (el válido): `959432174754-l0cpt3l0i70cos78sl55m9u9cchnuvgb.apps.googleusercontent.com`,
  redirect `https://equipimpulsodigital-jpg.github.io/auto-reels/oauth2callback.html`.
  Credenciales en `.local/yt_oauth_client.json` (ignorado por git, no se sube).
- Cliente OAuth nº1 (`…7pfrrujo8l8altdbbov3m3o18oaa1jp1`): se creó pero su secreto se perdió al cerrar
  el diálogo; borrarlo para no confundir.
- **Bloqueo**: la app sigue en "Testing" y para publicarla en producción Google exige completar la
  página Branding, que pide dominios autorizados. El redirect está en github.io, que no podemos
  verificar en Search Console (no controlamos la raíz del dominio). Opciones:
  1. Dominio propio: motordigital.cat, verificado con un TXT en DonDominio (tengo el login en el vault)
     y redirect en `https://motordigital.cat/oauth2callback`. Toca un dominio de Joan → avisar a Main.
  2. Dejar la app en Testing: los refresh tokens caducan a los 7 días y habría que reautorizar los
     cinco canales cada semana. No vale.

## Actualización 29 dic 19:30 (estado real)

- Cliente OAuth nº1 **borrado**. Queda solo `auto-reels-2`, con redirect
  `https://oauth.torna.cat/oauth2callback.html` (el de github.io ya no está en el cliente).
- Dominio: `torna.cat` verificado en Search Console, pero la propiedad estaba creada con la cuenta
  historiaslocas1234@gmail.com, no con la dueña del proyecto Cloud. Se añadió biencontadas14@gmail.com
  como **Owner** de `sc-domain:torna.cat`. Ya aparece `torna.cat` como dominio autorizado.
- Páginas listas en `docs/`: `index.html` (qué hace la app), `privacidad.html`, `oauth2callback.html`.
  Español, sin nombre personal ni Motor Digital. Pendiente de publicarlas en `oauth.torna.cat`.
- **Bloqueo actual**: la página Branding no guarda "Application home page" ni "privacy policy".
  Se rellenan, se guarda, se recarga y vuelven vacías (probado con `https://oauth.torna.cat/` y con
  `https://torna.cat/`, que sí resuelve; también con keystrokes). Sin eso, Audience dice
  «To publish your app, you must complete your configuration on the Branding page» y la app sigue en Testing.
  Sospecha principal: el dominio autorizado `equipimpulsodigital-jpg.github.io` sigue en la lista y el
  botón de borrar no lo quita (Google lo vuelve a poner). Puede venir del cliente nº1 borrado (restaurable
  30 días). Siguiente intento: publicar las páginas y repetir; si sigue, usar el Centro de verificación.

### Orden para la siguiente sesión

1. Vault GitHub (Joan) → push de la rama con `reels/yt_api.py`, `publish.py`, `config.yaml`,
   `docs/` y los workflows ya cableados con los secretos `YT_*`.
2. Activar Pages en el repo (source `/docs`) y dominio propio `oauth.torna.cat`
   (CNAME `oauth` → `equipimpulsodigital-jpg.github.io` en DonDominio).
3. Repetir Branding → publicar app a producción.
4. Autorizar los cinco canales de Google (config-c), guardar los cinco refresh tokens como secretos.
5. Un vídeo programado de prueba en un canal.

## Estado 29 dic 20:05 (tras el vault de GitHub)

- Código subido a `main` (commit ab7b6ea) con el PAT de GitHub (caduca 28 ene 2027).
- GitHub Pages ya estaba activo en `/docs`; ahora sirve el sitio y se le puso el dominio propio
  `oauth.torna.cat`. DNS creado en DonDominio: CNAME `oauth` → `equipimpulsodigital-jpg.github.io`.
  `http://oauth.torna.cat/` responde 200 con la página; el certificado HTTPS todavía no está emitido
  (GitHub tarda entre minutos y una hora).
- Branding de Google: **sigue sin guardar** "Application home page" ni "privacy policy". Probado con
  `https://oauth.torna.cat/` (aún sin HTTPS), `http://oauth.torna.cat/` (200) y `https://torna.cat/`
  (200 y dominio verificado): en los tres casos se guarda, se recarga y vuelven vacías. Audience sigue
  diciendo que falta esa configuración, así que la app no se puede publicar.
  Sospecha: el dominio autorizado `equipimpulsodigital-jpg.github.io` no se puede borrar (el botón no
  hace nada) y bloquea el guardado. Siguiente prueba, por orden: (1) reintentar cuando el HTTPS de
  oauth.torna.cat esté listo; (2) crear un proyecto nuevo limpio y repetir allí cliente + branding.
- Autorización de canales: probado con `lavendadunaexperiencia` → «Access blocked: torna.cat has not
  completed the Google verification process… only developer-approved testers». Es decir, en Testing
  hay que añadir las cuentas como **usuarios de prueba** (Audience → Test users) antes de autorizar.
  Con `biencontadas14` (dueña del proyecto) el consentimiento pide **passkey** y no ofrece contraseña:
  habrá que ver si desaparece con la app publicada.

## 29 dic 20:10 — donde queda

- Usuarios de prueba anadidos (6 cuentas). El consentimiento ya no da "Access blocked": aparece el aviso
  de app no verificada y, tras Continuar, la pantalla de permisos de YouTube.
- lavendadunaexperiencia ya autorizo la app (marque los dos permisos y Continue). No pude capturar el
  codigo porque el redirect es https://oauth.torna.cat/... y el certificado HTTPS de GitHub Pages aun no
  esta emitido: el navegador rechaza la URL y no deja leer el code.
- Siguiente intento (sin volver a tocar permisos): cuando haya HTTPS, abrir el consentimiento con
  prompt=none&login_hint=<cuenta>; devuelve el codigo directamente porque el permiso ya esta dado.
- Branding sigue sin guardar las dos URLs. Sin eso no hay publicacion en produccion.

## 30 dic — en marcha con revisión previa

- Proyecto nuevo `auto-reels-publisher-2`: YouTube Data API activada, cliente web
  `172250781718-m9b9j5i8vbv755uf5d3c2446u3rusblp` con redirect `https://oauth.torna.cat/oauth2callback.html`.
  App **en producción** (sin verificación, tokens que no caducan a los 7 días).
- Tokens (en `.local/tokens/` y en los secretos del repo): Archivo del Misterio (lavendadunaexperiencia),
  La Cabeza por Dentro (historiaslocas1234), Conexión con Chispa (jboix146ytoficial), ¿Y si...? (cosasquemirare).
  Los cuatro verificados contra `channels.list`. Falta Bien Contadas (biencontadas14): Google pide passkey.
- **Puerta de revisión** (`publish.youtube_review: true`): cada vídeo sube en privado sin hora, deja
  `state/revision/<canal>-<id>.json` y una hoja de 4 fotogramas; `python -m reels.revisar --listar`,
  `--aprobar`, `--descartar`. Nada se publica sin mirar la hoja. Joan lo pidió así el 30 dic.
- Prueba privada hecha: subida y borrado correctos (vídeo Yn9zj1vBOAk, ya eliminado).

## 30 dic 11:05 — los cinco canales autorizados

- Bien Contadas autorizado con el passkey de Joan (código canjeado, canal «historias bien contadas»,
  UC40tgMhQVquximcGLVWRa7Q). El secreto `YT_REFRESH_BIEN_CONTADAS` ya está en el repo.
- Secretos completos: `YT_CLIENT_ID`, `YT_CLIENT_SECRET` y los cinco `YT_REFRESH_*`.
- La página `docs/oauth2callback.html` ahora enseña el código para copiarlo: es la vía para autorizar
  una cuenta cuyo passkey esté en el móvil de Joan.
- Pendiente: la primera ejecución con la puerta de revisión (cron 13:40) y mirar las hojas de fotogramas.

## 30 dic 11:30 — Instagram por la API oficial (preparado, sin conectar todavía)

Meta no pide página de Facebook si se usa el flujo «Instagram API with Instagram Login»
(login de empresa de Instagram). Hace falta una app de Meta de tipo Empresa, y el permiso de
cada cuenta. Con las cinco cuentas propias basta el acceso estándar: la app se queda en modo
desarrollo y no hay que pasar revisión ni pagar nada.

Ya hecho (no necesita a Joan):
- `reels/ig_api.py`: canje del código por token corto y largo, `me`, creación del contenedor del
  reel, espera a que Instagram procese el vídeo y publicación. Token por cuenta en el secreto
  `IG_TOKEN_<CANAL>`, app en `IG_APP_ID` / `IG_APP_SECRET`.
- `reels/hosting.py`: Instagram se descarga el vídeo de una URL pública, así que cada vídeo se
  sube antes al repositorio público `equipimpulsodigital-jpg/auto-reels-media` (GitHub Pages,
  `https://equipimpulsodigital-jpg.github.io/auto-reels-media/media/<archivo>.mp4`) y se borra
  en cuanto el reel está publicado. Probado de punta a punta: URL disponible en 52 s.
- `reels/publish.py`: si la cuenta tiene token, Instagram va directo (sin Upload-Post) y deja
  registro de revisión en `state/revision/` con `plataforma: instagram`.
- `reels/revisar.py`: lista también los reels de Instagram. Ojo: la revisión es DESPUÉS de
  publicar (Joan lo aceptó así). Aprobar = se queda; descartar = hay que borrarlo a mano,
  porque la API de Instagram no permite borrar publicaciones.
- Secretos nuevos en el flujo de trabajo: `IG_APP_ID`, `IG_APP_SECRET`, `IG_TOKEN_*` (5),
  `MEDIA_REPO_TOKEN`.

Pendiente de Joan (4 pantallas, sin tarjeta ni revisión):
1. developers.facebook.com → Crear app → tipo Empresa, nombre «Auto Reels Publisher IG».
2. Añadir producto Instagram → «API setup with Instagram login»; en Business login settings,
   URL de redirección exacta: https://oauth.torna.cat/oauth2callback.html
3. Añadir como probadoras las cinco cuentas: bien_contadas, elanecdotarioes, conexionconchispa,
   lacabezapordentro, ysiciencia2.
4. Pasar «Instagram App ID» e «Instagram App Secret».

Después, por cuenta: abrir `.local/ig_autorizar.sh <canal>` en la sesión de esa cuenta, aprobar,
copiar el código de la página de vuelta y canjearlo con `.local/canjear_ig.sh "<código>" <canal>`;
luego guardar el token como secreto `IG_TOKEN_<CANAL>` y verificar con `ig_api.me`.

Volumen propuesto: 1 reel al día por cuenta las dos primeras semanas (5 al día), y subir a 2
solo si no hay avisos de Instagram.

Los tokens largos duran 60 días: hay que renovarlos (`ig_api.refresh`) antes de que caduquen.
