# Formato .qet (QElectroTech 0.9 / 0.100), lo que importa para generarlo

Contenido: 1. Estructura · 2. Definiciones · 3. Instancias · 4. Conductores · 5. Textos y formas · 6. Rótulo

## 1. Estructura

```xml
<project title="..." version="0.90">          <!-- "0.90" abre sin aviso en 0.9 y en 0.100 -->
  <properties/>
  <newdiagrams> border, inset, conductors, report </newdiagrams>   <!-- valores para folios nuevos -->
  <diagram title author date="20261127" folio="%id/%total" cols rows colsize="60" rowsize="80"
           height="rows*rowsize+20" displaycols displayrows displayAt="bottom" order="1" version="0.90">
    <defaultconductor .../> <elements/> <conductors/> <inputs/> <shapes/>
  </diagram>
  <collection><category name="import"><names/> ... <element name="x.elmt"><definition>…</definition></element>
</project>
```

- No hace falta la declaración `<?xml ?>`; QET la omite.
- `date`: `yyyyMMdd`, `null` (vacío) o `now`.
- Zona útil del folio: x de 20 a 20 + cols·colsize, y de 20 a 20 + rows·rowsize (el encabezado de filas y columnas mide 20). El rótulo va debajo.
- Las categorías de la colección llevan `<names><name lang="es">…</name></names>` (opcional). Tipo de la instancia: `embed://import/<categorías>/<archivo>.elmt`.

## 2. Definiciones (.elmt)

- `hotspot_x/hotspot_y/width/height`: rectángulo de la caja en coordenadas locales, desde (−hotspot_x, −hotspot_y). Múltiplos de 10 y que encierre todo el dibujo.
- `<terminal x y orientation="n|e|s|w" name type="Generic" uuid/>`: (x, y) es el **punto donde se conecta el conductor** (la punta). El dibujo debe llevar su propia patita hasta ese punto: con las opciones por defecto, los terminales no se exportan.
- `<text x y text font color rotation/>`: (x, y) es la **línea de base izquierda**. No tiene alineación: para alinear a la derecha, restar el ancho estimado.
- Fuente: «Sans Serif» se resuelve como **DejaVu Sans** en el flatpak. Ancho ≈ Σ anchos de glifo × pt·96/72 / 1000 (tabla en `qet_lib.py`). 7 pt ≈ 9,3 px de alto.
- `font="Sans Serif,7,-1,5,50,0,0,0,0,0"` (el 5.º campo es el peso: 50 normal, 75 negrita).
- Los `<dynamic_text>` de la definición **no aparecen** en las instancias cargadas desde el proyecto: solo se ven los `dynamic_elmt_text` de la instancia.
- Muchos símbolos de `11_singlepole/500_home_installation` (lámpara, ventilador, interruptor) son **unifilares, con un solo terminal**: para multifilar, buscar en `10_allpole` o dibujar uno propio. Elegir símbolos con terminales en la grilla de 10 (p. ej., `lamp.elmt` los tiene a 4 px y `moteur_mono.elmt` fuera de la grilla).
- Colección oficial del flatpak: `~/.local/share/flatpak/app/org.qelectrotech.QElectroTech/current/active/files/share/qelectrotech/elements/`. Para buscar: `grep -rl '<name lang="es">[^<]*Final de carrera' --include=*.elmt` y contar terminales con `grep -c '<terminal'`.

## 3. Instancias (`<element>`)

```xml
<element type="embed://import/..." x y z="10" orientation="0..3" uuid="{…}" prefix="" freezeLabel="false">
  <terminals><terminal id="17" x y orientation="0..3"/>…</terminals>
  <inputs/>
  <elementInformations><elementInformation name="label" show="1">F1</elementInformation></elementInformations>
  <dynamic_texts>
    <dynamic_elmt_text x y rotation uuid font text_from="UserText" frame="false" text_width="-1"
        Halignment="AlignLeft" Valignment="AlignTop" keep_visual_rotation="false"><text>F1 · 1 A</text></dynamic_elmt_text>
  </dynamic_texts>
  <texts_groups/>
</element>
```

- (x, y) de la instancia = hotspot en la escena.
- `orientation`: 0 = 0°, 1 = 90° horario, 2 = 180°, 3 = 270°. Punto rotado: o = 1 → (x, y) ↦ (−y, x).
- **Cada terminal de la definición debe figurar en `<terminals>`** con x, y = punta **corrida 4 px hacia el elemento** (n: y+4, s: y−4, e: x−4, w: x+4) y la orientación **sin rotar** (n=0, e=1, s=2, w=3). Si no coinciden, QET descarta el elemento. `id`: entero único en el folio.
- `dynamic_elmt_text`: (x, y) = esquina superior izquierda, en coordenadas del elemento (rotan con él). Para un texto horizontal en un elemento rotado: posición = rotar(dx, dy, −o) y `rotation` = −90·o mod 360.

## 4. Conductores

```xml
<conductor terminal1="17" terminal2="42" x="0" y="0" type="multi" num="GPIO 17" displaytext="1"
    color="#1a2a8c" bicolor="false" color2="#000000" dash-size="4" numsize="7" condsize="1"
    vertirotatetext="270" horizrotatetext="0" vertical-alignment="AlignRight" horizontal-alignment="AlignBottom"
    formula="" cable="" bus="" function="" tension_protocol="" conductor_color="" conductor_section=""
    onetextperfolio="0" text_color="#000000" freezeLabel="false">
  <segment orientation="horizontal" length="40"/><segment orientation="vertical" length="-20"/>
  <sequentialNumbers/>
</conductor>
```

- Se puede referenciar por id entero (`terminal1/terminal2`) o por uuid (`element1` + `terminal1` = uuid del terminal en la definición); los dos formatos se mezclan sin problema.
- Recorrido: tramos desde la punta del terminal1; la suma de largos debe dar la punta del terminal2 (tolerancia 1 px) y **tiene que haber al menos 2 tramos** (una recta se parte en dos). Si no cierra, QET ignora los tramos y traza solo.
- Color de línea: `color`. PE verde y amarillo: `color="#1a9c3a" bicolor="true" color2="#f2d200" dash-size="4"`.
- `num` es el texto; `displaytext="1"` lo muestra sobre el tramo más largo (girado en los verticales). Alineación: `vertical-alignment="AlignRight"` (a la derecha de los verticales) y `horizontal-alignment="AlignBottom"` (encima de los horizontales); con `AlignVCenter` queda encima de la línea. `userx/usery` fijan la posición del texto (coordenadas de escena si x = y = 0).
- Varios conductores pueden salir del mismo terminal: para dibujar un bus, encadenar terminal a terminal o superponer los tramos comunes. QET dibuja solo el punto de unión donde se separan conductores que comparten un terminal; un cruce de conductores sin terminal común queda sin punto.
- Para una derivación en T (p. ej., una resistencia de pull-down), conectar el conductor al terminal del destino y superponer su recorrido al de la línea: QET pone el punto en la bifurcación.

## 5. Textos sueltos y formas

- `<inputs><input x y rotation="0" font text="<html…>"/>`: texto del folio; acepta el HTML de Qt (un `<p>` por línea).
- `<shapes><shape type="Line|Rectangle|Ellipse" x1 y1 x2 y2 z="0" is_movable="1" closed="0"><pen style="SolidLine|DashLine" widthF="1" color="#…"/><brush style="NoBrush" color="#000000"/></shape>`.

## 6. Rótulo y exportación

- El rótulo por defecto muestra autor, fecha, título del folio y «Folio: %id/%total».
- El diálogo Exportar propone `1_<título del folio en minúsculas, espacios → _>.<ext>` en la carpeta del .qet.
- El PNG sale del tamaño pedido, con todo el folio y el rótulo (el tamaño por defecto es el de la escena en px).
- El SVG es de Qt: `width/height` en mm a 72 ppp, sin `viewBox`, con el contenido bajo `transform="matrix(0.72,…)"` (viewBox = tamaño en pt × 0.72) y `font-family="Sans Serif"` (textos de elementos) o la fuente del sistema (rótulo).
