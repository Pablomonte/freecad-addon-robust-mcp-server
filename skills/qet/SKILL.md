---
name: qet
description: Generar, revisar y exportar esquemas eléctricos de QElectroTech (.qet) sin interfaz gráfica. Usar cuando haya que crear o modificar un archivo .qet desde código (elementos, bloques propios con terminales con nombre, conductores con recorrido y color), abrirlo en el flatpak de QElectroTech dentro de Xvfb para verlo, capturar la pantalla o exportar el folio a PNG, SVG o PDF. También para buscar símbolos en la colección oficial de QET.
---

# QElectroTech sin ventana

## Herramientas

- `scripts/qet_lib.py`: biblioteca (solo stdlib) para escribir el .qet: `Definicion.desde_archivo` (símbolos .elmt), `Bloque` (símbolos propios: rectángulo, patitas, textos con alineación estimada), `Folio` (elementos, conductores con puntos de paso, textos y formas), `verificar()` (terminales y recorridos) y `escribir()`. Copiarla junto al generador del proyecto e importarla.
- `scripts/qet_xvfb.sh`: abre el .qet en el flatpak `org.qelectrotech.QElectroTech` dentro de Xvfb `:99`, ajusta el zoom, saca capturas, exporta por el diálogo y cierra limpio. Ver el encabezado del script.
- `references/formato.md`: estructura del XML y las reglas que hacen que QET acepte o descarte elementos y recorridos. Leerla antes de escribir XML a mano o de tocar `qet_lib.py`.

## Flujo

1. Copiar a una carpeta del proyecto los símbolos oficiales que se usen (`elementos/`) y generar los bloques propios con `Bloque`. Revisar cuántos terminales tiene cada símbolo: los de instalación domiciliaria (`11_singlepole`) son unifilares.
2. Escribir el generador: posiciones en una grilla de 10 px, terminales en la grilla, conductores con `via=[(x, y), …]` ortogonales. Correr `verificar()` y abortar si hay errores.
3. Ver el resultado:

   ```bash
   export QET_TMP=<scratchpad>/qetx
   S=~/.claude/skills/qet/scripts/qet_xvfb.sh
   $S abrir esquema.qet && $S foto vista.png 1392:900:258:150   # recorte del área del folio
   ```

   Para revisar detalles, exportar un PNG grande en lugar de ampliar la captura. Corregir posiciones y repetir.
4. Exportar: `$S exportar svg`, `$S exportar png X,Y ANCHO` (X,Y del campo de tamaño, medido en una foto del diálogo abierto con `$S tecla ctrl+shift+x`; cerrarlo con `$S tecla Escape` antes de exportar) y renombrar si hace falta. PDF: `$S svg2pdf folio.svg folio.pdf A3`.
5. `$S cerrar` siempre al final (y antes de volver a abrir).

## Trampas

- `flatpak run` sin `--config-dir` usa la configuración del usuario (recientes, geometría): el script la aísla. El flatpak no ve `/tmp` sin `--filesystem`.
- Al matar QET quedan autoguardados en `~/.var/app/org.qelectrotech.QElectroTech/data/stalefiles/QElectroTech/`, y al abrir de nuevo aparece «¿abrir archivos de restauración?», que bloquea los atajos. `cerrar` borra solo los de los archivos que abrió.
- Sin gestor de ventanas no anda `xdotool windowactivate` ni `key --window`: hacer clic en la barra de estado (no en el folio: selecciona o, con doble clic, edita un elemento) y mandar las teclas sin `--window`.
- La ventana se llama «QElectroTech» antes de cargar el proyecto: esperar a que la pantalla quede estable antes de `ctrl+9` (ajustar al folio).
- En el diálogo Exportar, las posiciones de la fila del folio dependen del largo del título; el combo Formato (145,357) y el botón Exportar (640,561) están fijos en el diálogo de 800 × 590.
- `pkill -f 'Xvfb :99'` dentro de un comando que contiene ese texto se mata a sí mismo: usar `pgrep -f '^Xvfb :99 '`.
- El archivo exportado aparece antes de que QET termine de escribirlo; `exportar` espera a que se cierre el diálogo y el tamaño quede fijo. Si se exporta a mano, no mover el archivo enseguida.
- El SVG de QET no tiene `viewBox` (no escala) y usa «Sans Serif», que los navegadores muestran con serif. `svg2pdf` lo corrige en una copia.
- QET no exporta desde la línea de comandos (solo `--common-elements-dir`, `--config-dir`, `--lang-dir`).
