#!/bin/bash
# QElectroTech (flatpak) en un Xvfb sin ventana: abrir, capturar, exportar y cerrar.
#
#   qet_xvfb.sh abrir ARCHIVO.qet        abre en una ventana de 1920x1080 y ajusta el zoom al folio
#   qet_xvfb.sh foto SALIDA.png [W:H:X:Y] captura la pantalla (recorte opcional, formato de ffmpeg crop)
#   qet_xvfb.sh exportar png|svg|dxf [X,Y ANCHO]
#                                         Archivo → Exportar a la carpeta del .qet, con el nombre que
#                                         propone QET («1_<título del folio>.<ext>»). Para fijar el tamaño
#                                         del PNG: X,Y = centro de un campo de tamaño de la fila del folio
#                                         (medido en una foto; relativo al diálogo) y ANCHO = valor (el candado
#                                         de proporción viene puesto). Imprime la ruta del archivo escrito.
#   qet_xvfb.sh svg2pdf FOLIO.svg SALIDA.pdf [A3|A4]
#                                         PDF vectorial apaisado del SVG exportado (Chromium sin ventana)
#   qet_xvfb.sh tecla TECLAS...           xdotool key a la ventana con foco (p. ej. ctrl+9)
#   qet_xvfb.sh cerrar                    cierra QET y Xvfb y borra los autoguardados que dejan
#
# Variables: QET_DISPLAY (:99), QET_TMP (carpeta de trabajo; por defecto /tmp/qet-xvfb-$USER).
set -u
D=${QET_DISPLAY:-:99}
TMP=${QET_TMP:-/tmp/qet-xvfb-$USER}
APP=org.qelectrotech.QElectroTech
STALE=$HOME/.var/app/$APP/data/stalefiles/QElectroTech
mkdir -p "$TMP/conf"
export DISPLAY=$D

esperar_fin() { for p in "$@"; do tail --pid="$p" -f /dev/null; done; }

cerrar() {
    local ps f enc
    ps=$(pgrep -f "^qelectrotech --config-dir=$TMP/conf")
    [ -n "$ps" ] && kill $ps && esperar_fin $ps
    ps=$(pgrep -f "^Xvfb $D ")
    [ -n "$ps" ] && kill $ps && esperar_fin $ps
    # Al matar QET quedan autoguardados que al abrir de nuevo muestran «archivos de restauración».
    # Se borran solo los de archivos abiertos con este script.
    if [ -f "$TMP/abiertos" ]; then
        while read -r f; do
            enc=$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' "$(dirname "$f")")
            rm -f "$STALE/$(basename "$f")"*"file_$enc"*
        done < "$TMP/abiertos"
        rm -f "$TMP/abiertos"
    fi
}

# Clic de foco en la barra de estado: sin gestor de ventanas no hay windowactivate, y un clic en
# el folio seleccionaría (o con doble clic editaría) un elemento.
foco() { xdotool mousemove 960 1068 click 1; }

# Espera a que la pantalla deje de cambiar (QET dibuja el proyecto después de mostrar la ventana).
estable() {
    local a b n=0
    a=$(ffmpeg -loglevel error -f x11grab -video_size 1920x1080 -i "$D" -frames:v 1 -f md5 - 2>/dev/null)
    while [ $n -lt 3 ]; do
        b=$(ffmpeg -loglevel error -f x11grab -video_size 1920x1080 -i "$D" -frames:v 1 -f md5 - 2>/dev/null)
        if [ "$a" = "$b" ]; then n=$((n + 1)); else n=0; a=$b; fi
    done
}

abrir() {
    local f W
    f=$(realpath "$1")
    cerrar
    Xvfb "$D" -screen 0 1920x1080x24 >/dev/null 2>&1 &
    until xdpyinfo >/dev/null 2>&1; do :; done
    echo "$f" >> "$TMP/abiertos"
    # --config-dir: no tocar la configuración ni los recientes del usuario.
    # --filesystem: el flatpak ve el home, pero no /tmp.
    flatpak run --filesystem="$(dirname "$f")" "$APP" --config-dir="$TMP/conf" "$f" > "$TMP/qet.log" 2>&1 &
    W=$(timeout 60 xdotool search --sync --onlyvisible --name '^QElectroTech$' | head -1)
    [ -n "$W" ] || { echo "QET no abrió; ver $TMP/qet.log" >&2; exit 1; }
    echo "$W" > "$TMP/win"
    xdotool windowsize "$W" 1920 1080 windowmove "$W" 0 0
    estable
    foco
    xdotool key ctrl+9
    estable
    if [ "$(xdotool search --onlyvisible --name '.' 2>/dev/null | wc -l)" -gt 1 ]; then
        echo "aviso: hay un diálogo abierto (ver con «foto»)" >&2
    fi
}

foto() {
    if [ $# -ge 2 ]; then
        ffmpeg -loglevel error -y -f x11grab -video_size 1920x1080 -i "$D" -frames:v 1 -vf "crop=$2" "$1"
    else
        ffmpeg -loglevel error -y -f x11grab -video_size 1920x1080 -i "$D" -frames:v 1 "$1"
    fi
}

dialogo() {
    timeout 15 xdotool search --sync --onlyvisible --name "$1" | head -1
}

exportar() {
    local fmt=$1 idx dlg dir antes nuevo
    case $fmt in png) idx=0 ;; jpg) idx=1 ;; bmp) idx=2 ;; svg) idx=3 ;; dxf) idx=4 ;;
        *) echo "formato: png, jpg, bmp, svg o dxf" >&2; exit 2 ;; esac
    dir=$(dirname "$(tail -1 "$TMP/abiertos")")
    foco
    xdotool key ctrl+shift+x
    dlg=$(dialogo 'Exportar los folios')
    [ -n "$dlg" ] || { echo "no apareció el diálogo de exportación" >&2; exit 1; }
    if [ $# -ge 3 ]; then
        xdotool mousemove --window "$dlg" "${2%,*}" "${2#*,}" click --repeat 3 1
        xdotool key ctrl+a type "$3"
        xdotool key Tab
    fi
    # combo «Formato» (posición fija en el diálogo de 800x590) y su ítem
    xdotool mousemove --window "$dlg" 145 357 click 1
    xdotool mousemove --window "$dlg" 115 $((385 + 26 * idx)) click 1
    antes=$(date +%s.%N)
    xdotool mousemove --window "$dlg" 640 561 click 1
    timeout 30 bash -c "until find '$dir' -maxdepth 1 -name '*.$fmt' -newermt '@$antes' | grep -q .; do :; done"
    nuevo=$(find "$dir" -maxdepth 1 -name "*.$fmt" -newermt "@$antes" | head -1)
    [ -n "$nuevo" ] || { echo "no se escribió ningún .$fmt en $dir" >&2; exit 1; }
    # El archivo aparece antes de que QET termine de escribirlo: esperar a que se cierre el
    # diálogo y a que el tamaño deje de cambiar.
    timeout 60 bash -c "while xdotool search --onlyvisible --name 'Exportar los folios' >/dev/null 2>&1; do :; done"
    local t0=-1 t1
    t1=$(stat -c %s "$nuevo")
    while [ "$t0" != "$t1" ]; do t0=$t1; estable; t1=$(stat -c %s "$nuevo"); done
    echo "$nuevo"
}

svg2pdf() {
    # El SVG de Qt no tiene viewBox (no escala) y usa «Sans Serif», que los navegadores no
    # resuelven (sale con serif): se corrigen en una copia y se imprime con Chromium.
    local svg pdf hoja dir w h vw vh
    svg=$(realpath "$1"); pdf=$(realpath -m "$2"); hoja=${3:-A3}
    dir=$(mktemp -d "$TMP/svg2pdf.XXXX")
    read -r w h < <(python3 - "$svg" <<'PY'
import re, sys
t = open(sys.argv[1], encoding="utf-8").read(2000)
w, h = re.search(r'width="([\d.]+)mm" height="([\d.]+)mm"', t).groups()
print(w, h)
PY
)
        # Qt escribe el contenido a 72 ppp con transform 0.72: viewBox = tamaño en pt × 0.72
    vw=$(python3 -c "print(round($w / 25.4 * 72 * 0.72, 2))"); vh=$(python3 -c "print(round($h / 25.4 * 72 * 0.72, 2))")
    sed -e "0,/<svg width=\"${w}mm\" height=\"${h}mm\"/s//<svg width=\"${w}mm\" height=\"${h}mm\" viewBox=\"0 0 $vw $vh\"/" \
        -e 's/font-family="Sans Serif"/font-family="DejaVu Sans"/g' "$svg" > "$dir/folio.svg"
    printf '<!doctype html><meta charset="utf-8"><style>@page{size:%s landscape;margin:8mm}html,body{margin:0}img{width:100%%;height:auto;display:block}</style><img src="folio.svg">' "$hoja" > "$dir/folio.html"
    chromium --headless --disable-gpu --no-pdf-header-footer --print-to-pdf="$pdf" "file://$dir/folio.html" 2>/dev/null
    rm -rf "$dir"
    [ -s "$pdf" ] && echo "$pdf"
}

cmd=${1:-}; shift || true
case $cmd in
    abrir) abrir "$@" ;;
    foto) foto "$@" ;;
    exportar) exportar "$@" ;;
    svg2pdf) svg2pdf "$@" ;;
    tecla) foco; xdotool key "$@"; estable ;;
    cerrar) cerrar ;;
    *) sed -n '2,20p' "$0"; exit 2 ;;
esac
