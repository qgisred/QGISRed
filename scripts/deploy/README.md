# Publicación del plugin en el servidor de la UPV

El ZIP del plugin lo construye el workflow **Release** y se publica como release de este repo
(`v<versión>`, con el asset `QGISRed_v<versión>.zip`). El servidor de la UPV (Plesk de
`qgisred.webs.upv.es`) solo es accesible desde su VPN, así que GitHub Actions no puede subir nada por
FTP: el servidor **descarga** el ZIP.

```
Actions > Release ──► release v<versión> (QGISRed_v<versión>.zip)
                                  ▲
   Plesk, cada 5 min: scripts/deploy/plesk-sync-plugin.php ──► httpdocs/files/plugin/
```

## Qué hace el workflow (`.github/workflows/release.yml`)

Se lanza a mano (Actions > Release > Run workflow, en `master`) y pide si es **beta** u **official**.

- Lee la versión de `metadata.txt`: hay que cambiarla antes en un commit (`scripts/release.py` lo hace
  en local, junto con `DependenciesVersion` en `qgisred.py`).
- Construye el ZIP con `scripts/MakeZip.bat`, el mismo script de las pruebas locales, y por tanto con la
  misma lista de exclusiones. Antes desactiva `autocrlf` para que los saltos de línea sean los del repo.
- Crea (o actualiza) la release `v<versión>`: una **beta** queda marcada como pre-release y una
  **official** como la última (`latest`). Sube el ZIP con `--clobber`: relanzarlo para la misma versión lo
  reemplaza.
- En una rama que no sea `master` solo construye el ZIP y no publica nada.

El repo es público: la release y su ZIP los ve cualquiera. Una beta se puede borrar de GitHub cuando
no haga falta; eso no quita el ZIP que ya está en el servidor.

## Qué hace el script (`plesk-sync-plugin.php`)

Cada ciclo hace una llamada a GitHub con la lista de releases `v<X.Y.Z>` y compara, para el asset
`QGISRed_v<versión>.zip`, su **marca** (id + fecha de actualización) con la que guardó la última vez. No
mira el disco para decidir si hay algo nuevo.

- **Marca igual** (y el ZIP está en su sitio): no hace nada ni descarga nada.
- **Asset nuevo o cambiado**: descarga a un temporal, comprueba el tamaño, que sea un zip válido y que
  contenga `QGISRed/metadata.txt`, y lo mueve sobre `files/plugin/QGISRed_v<versión>.zip` con un renombrado
  atómico. Si ya había uno (por ejemplo, subido a mano), lo **reemplaza**.
- Si falla algo, el ZIP que ya había queda como estaba, la marca no se actualiza y el siguiente ciclo lo
  reintenta.
- Si borras un ZIP del servidor, vuelve en el siguiente ciclo (mientras la release exista).
- **Nunca borra nada.** Ignora las etiquetas que no son `v<X.Y.Z>`, los borradores y los assets con otro
  nombre. Publica tanto las betas como las oficiales.

Argumentos: sin argumento despliega en `httpdocs/files/plugin`; `httpdocs/files/plugin<sufijo>` despliega en
una carpeta de pruebas (por ejemplo `httpdocs/files/plugin-test`). Las marcas son independientes por destino.

## Configuración en Plesk

Igual que la web, el manual y las dependencias (`QGISRed_web`, `QGISRed_usermanual`, `QGISRed_dependencies`):

- El script puede estar en la raíz de la cuenta o en una subcarpeta como `deploy/`: busca la raíz de la
  cuenta (la carpeta más externa que contiene `httpdocs/`).
- El mismo `.github-token` de una línea (raíz de la cuenta o junto al script). Como este repo es público,
  basta que el token sea válido; **caduca al año** (creado en dic 2026). Nunca va en el repo.
- Tarea programada «Run a PHP script» con `plesk-sync-plugin.php`, PHP 8.2, cron `*/5 * * * *`,
  notificación «Errors only».
- Estado en `.sync-state/` (raíz de la cuenta): `plugin-<destino>.stamps.json` y el log `sync-manual.log`.
