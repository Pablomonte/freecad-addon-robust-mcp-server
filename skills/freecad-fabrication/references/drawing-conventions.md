# Drawing conventions

## Set of drawings

- Code by assembly and part: `PROJECT-V3-CC-PP`. `CC-00` is the assembly drawing. The file name is the code plus the title.
- One scale per sheet. A detail at another scale is another sheet of the same drawing: H2, H3.
- Minimal title block: code, title, material, quantity, scale, revision and date.
- Drawings go out as PDF. DXF files are only for parts that are cut, one per part. A DXF of the whole sheet, with title block and fills, only confuses.
- Record the SHA-256 of every output to see which ones a change really touched.

## Dimensions

- One zero per direction. Two origins on the same row (from the back and from the door) get mixed up. If a measure from the other edge helps, add it as a single ordinary dimension.
- Choose as zero an edge that can be reached with a square on the real part.
- Rows of holes: coordinates from the zero (`View.ordinates`), the way they are marked. Overall sizes: ordinary dimensions.
- Use the decimals that the part needs: a pitch of 48.75 shown as 48.8 is a wrong part.
- Same mark (T1, K2...) in the drawing, the DXF, the template and the text of the manual.

## Balloons

- In columns at both sides of the view (`Sheet.balloon_column`), or in rows above and below if it is wide. Each one at the height of what it points to, so lines are horizontal.
- When they crowd, spread them without changing their order: lines never cross.
- Keep them off the dimension figures (`avoid`, `knee`).
- The parts list goes on every sheet that has balloons, from the same function.

## Cutting DXF

- 1:1, in mm, origin at the reference corner, only the part.
- The operation is in the layer: `THROUGH_D4_5`, `HOLE_D8_P13`, `BACK_...` for the opposite face, `EDGE_...` for holes into an edge, `FOLD`, `MARK` for crosses. Dimensions and texts on their own layers, to turn off.
- Say in the label which face is drawn. A panel with blind holes on the wrong face is scrap.
- Contours must close. `add_contour` rejects the open ones.
- Verify with a reader that is not the writer: `ezdxf` audit, and FreeCAD's importer.

## Sheet metal

- Flat size = legs − setbacks + allowances, with `K` assumed (0.4 is a start). Say it in the drawing and ask for a test strip.
- Show the fold lines and the direction of each fold.

## Drilling templates

- They rest on a corner that exists on the assembled furniture (roof and back, floor and back), not on a theoretical axis.
- A 100 mm bar and a 50 mm square on every template: measure both, printers scale each direction differently.
- Print at 100 %. On A4, overlapping 10 mm, with the page name (A1, B1...) in the margin.
- Draw dashed the outline of the part that goes there: it shows a mistake before drilling.
