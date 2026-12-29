# Changelog

## Sin publicar

### Añadido

- **Zapata aislada completa (`foundationcalc.zapatas`)**, EN 1997-1 DA-2 con Anejo Nacional español y EN 1992-1-1:
  combinaciones EN 1990, vuelco, excentricidad, hundimiento, deslizamiento, asiento, flexión, cuantía mínima, cortante,
  punzonamiento, anclaje y fisuración; dimensionado, lotes desde CSV, memoria PDF, página web y orden `foundationcalc-zapatas`.

- **NSR-10 (Colombia) en `zapatas`**, seleccionable con `ZapataNSR10`: combinaciones B.2.3 y B.2.4, Título H (factores directos e
  indirectos) o capacidad admisible del estudio, volcamiento, deslizamiento, asentamiento y Título C. Comprueba, dimensiona y calcula lotes,
  con memoria PDF, página web y orden `--norma NSR-10`.

- **Muro en ménsula completo (`foundationcalc.muros`)**: añade a las comprobaciones de terreno la estabilidad global (Bishop,
  DA-3 con γM = 1,80 o 1,50), asiento y giro, y el armado con flexión, cortante, fisuración y anclaje. Memoria PDF y
  página web, que sustituye a la anterior. Si falta un dato, el resultado es INCOMPLETO.
- **Pilotes con encepado (`foundationcalc.pilotes`)**, EN 1997-1 DA-2 con Anejo Nacional español: hundimiento a corto y largo
  plazo, bloque, arranque, rozamiento negativo, tope estructural, asiento, carga horizontal, armado del pilote y encepado de
  1, 2 o 4 pilotes; búsqueda de longitud, memoria PDF y página web.
- **Losas de cimentación (`foundationcalc.losas`)**, EN 1997-1 DA-2 con Anejo Nacional español y EN 1992-1-1: placa sobre
  balasto y sobre medio elástico estratificado, sin tracciones; hundimiento, subpresión (UPL), asiento, distorsión, mallas y
  refuerzos, fisuración, cortante y punzonamiento; búsqueda de canto, memoria PDF y página web.
- **Cuadro de zapatas en una sola tabla**: el CSV de `zapatas` admite `Lx`, `Ly`, `h`, `D`, `exc_x`, `exc_y` y el armado de cada pilar.
  Las que traen medidas se comprueban y las demás se dimensionan. También en la página web, con la tabla editable. La memoria del lote
  empieza con el cuadro, incluidas las zapatas que dan error, y el cálculo usa varios procesos.
- **Reacciones de ETABS y SAP2000 (`zapatas.etabs`)**: la tabla «Joint Reactions», en Excel o CSV, pasa al cuadro de zapatas con sus unidades y
  signos. Envolventes y espectros, con todas las combinaciones de signo. No deja entrar una combinación como acción simple. También en la página web.
- Columna `pendiente` en el cuadro de zapatas: mientras tenga texto, el resultado no puede ser CUMPLE.
- `q_Rk` en `zapatas`, `muros` y `losas`: resistencia característica al hundimiento del estudio geotécnico, comprobada en ELU con γR;v.
  Antes solo cabía `q_adm`, que se compara en ELS.
- `talud_frontal` en `zapatas`, `muros` y `losas`: terreno descendente junto a la cimentación. Reduce el hundimiento con factores que
  reproducen los valores publicados por el Ministerio de Transportes o, si son menores, con los del CTE. Entra también en la estabilidad global, para la que hace falta su altura.
- `zapatas`: pilar descentrado (`exc_x`, `exc_y`) para medianería y esquina.
- `muros`: situación sísmica (`sismo`) según EN 1998-5: Mononobe-Okabe, inercias, deslizamiento, hundimiento, estabilidad global y armado.
- `zapatas`: estabilidad global junto a un talud también con sismo (EN 1998-5 §4.1.3.3); antes, INCOMPLETO.
- `zapatas`: situación sísmica (`sismo`) según EN 1998-5: deslizamiento, hundimiento con los Anexos D y F, y armado.
- `zapatas.centradora`: viga centradora entre una zapata de medianería y otra interior, con su página web y su memoria.
- `losas`: un perímetro que cruza la losa de lado a lado ya no divide por cero.
- Estabilidad global de `zapatas` y `losas` junto a un talud (Bishop, DA-3), con la carga de la cimentación en la coronación.
- `losas`: armadura de punzonamiento en pilares interiores (`armadura_punzonamiento=True`), EN 1992-1-1 §6.4.5.
- `losas`: `zonas_ks`, rectángulos con otro módulo de balasto.
- Contraste con ejemplos publicados de zapata, muro, pilotes, encepado y losa (`tests/test_contraste_publicado.py`).
- `pile_capacity_multi`: código `ES`, con γ = 1,55 y coeficiente de modelo 1,40.
- `analysis.global_stability`: Bishop simplificado con búsqueda del círculo pésimo.
- `CantileverWallDesigner.check().estado`: NO CUMPLE o INCOMPLETO, nunca CUMPLE; también en el PDF y el escritorio.

### Corregido

- `zapatas`: el canto útil de las barras según Y descuenta el diámetro real de las de X, en las que apoyan; antes suponía el suyo propio. Con barras
  más gruesas en X quedaba del lado inseguro. **Cambia resultados** si los diámetros son distintos en cada dirección.
- `losas`: el canto útil de las barras según Y descuenta la barra más gruesa de X en esa cara, en la que apoyan; antes suponía la suya propia.
  **Cambia resultados** si los refuerzos tienen diámetros distintos en cada dirección.
- Lotes de `zapatas`: un proyecto con sismo repetía en todos los pilares los esfuerzos sísmicos de uno; ahora se rechaza. Con `--solo-comprobar`,
  una zapata menor que su pilar se agrandaba sin avisar; ahora da error. Se leen también los CSV que Excel guarda sin UTF-8.
- `zapatas`, `losas` y `muros`: el hundimiento se comprueba también con el CTE DB SE-C (Anejo F.1.1, γR = 3 con acciones características), y los `muros`,
  además, a vuelco y deslizamiento. Antes podían dar CUMPLE sin cumplir el CTE. `q_Rk` se comprueba también dividida por 3. **Cambia resultados**.
- `muros`: con cohesión en el relleno, el criterio del CTE ya no puede dar CUMPLE, porque 6.2.5 pide un coeficiente de empuje no inferior a 1. **Cambia resultados**.
- `muros`: nuevo dato `tipo_relleno` («granular» o «fino»). Un limo o una arcilla con c' = 0 podía dar CUMPLE con el CTE; ahora, sin un relleno
  declarado granular, no puede. Los archivos guardados se abren igual, pero dan INCOMPLETO hasta que se indica el tipo. **Cambia resultados**.
- `CoeficientesMuro.espana("otras")` queda solo con EN 1997-1, como en `zapatas`.
- `zapatas` y `losas`: el vuelco y el deslizamiento se comprueban también con el CTE DB SE-C, Tabla 2.1. Antes, una zapata podía dar CUMPLE a vuelco
  sin cumplir el CTE, y no se avisaba. Se elige en `coeficientes.criterio_equilibrio`. **Cambia resultados**.
- `zapatas`: el reparto de presiones se detenía por redondeo en combinaciones corrientes y dejaba sin comprobar la flexión, el cortante y el
  punzonamiento. `dimensionar` ya no acepta una zapata con el hormigón sin comprobar. **Cambia resultados**.
- `zapatas`: número real de barras (`n`) y armadura superior existente (`armado_sup_x`, `armado_sup_y`). Con el armado inferior dado, la superior que
  hace falta ya no se da por puesta: INCOMPLETO. **Cambia resultados**.
- `losas` y viga centradora: en el vuelco, lo que levanta en un pilar, o el tiro de la viga, ya no se resta de lo que comprime en otro punto; y la gravedad
  excéntrica dentro de la planta deja de contar como vuelco. **Cambia resultados**.
- Página web de zapatas: al calcular se perdían los coeficientes de estabilidad global del proyecto abierto.
- `muros` con sismo en arcilla (cu): la búsqueda de la estabilidad global no llegaba a los círculos anchos con el centro muy alto (F = 1,19 en vez de 0,84).
  Un CUMPLE con cu y sismo dice ahora hasta qué profundidad vale. **Cambia resultados**.
- Sismo junto a un talud en arcilla (cu): la búsqueda llegaba a círculos de kilómetros y F ≈ 0. Ahora tiene tope de profundidad y, si solo cumple
  por ese tope, el resultado es INCOMPLETO; también en `muros`, donde antes daba CUMPLE. **Cambia resultados**.
- Zapata rígida junto a un talud con la carga hacia el lado contrario: se aceptaban arcos que salían a través de su frente (falso NO CUMPLE).
- Taludes sin drenaje: se descartaban círculos válidos que acaban casi en vertical, y la búsqueda perdía precisión en el borde de la carga (en un caso, F = 1,04 en vez de 0,91). **Cambia resultados**.
- `losas`: junto a un talud ya no se cuentan círculos que saldrían a través del frente de la losa (falso NO CUMPLE).
- `zapatas`, `losas`: junto a un talud más bajo que la profundidad de apoyo ya no se cuentan círculos que atraviesan la cimentación (falso NO CUMPLE).
- Taludes: una capa delgada que aflora se busca siempre; antes se descartaba si el talud era alto y podía dar CUMPLE. **Cambia resultados**.
- Muros: el peso del alzado de espesor variable se aplica en su centro de gravedad, con el trasdós vertical; antes, en el centro de su base.
- **Segunda ronda de la auditoría. Cambia resultados**:
  1. `losas`: el momento en la cara del pilar salía corto según la malla (hasta un 17 % en pilares interiores y un 25 % en esquinas); se corrige con una malla fina local.
  2. `zapatas`, `losas` y `muros` junto a un talud: no se veía la rotura somera de una capa que aflora en él (F = 1,12 frente a 0,73).
  3. `muros` junto a un talud: se contaban círculos que cortan el hormigón con la resistencia del relleno (falso NO CUMPLE).
  4. Aviso cuando la única carga permanente lleva horizontal o momento y no declara `origen`.
  5. `muros` junto a un talud: el nivel freático quedaba por encima del terreno donde el talud baja más que él (falso NO CUMPLE).
- **Auditoría independiente de `zapatas`, `muros`, `pilotes` y `losas`. Cambia resultados**, casi siempre a más desfavorable:
  1. Pilotes de cabeza empotrada con carga horizontal: el momento de empotramiento ya entra en el reparto de axiles.
  2. Estratos situados bajo 1,5·B: se comprueban con la zapata equivalente (2:1).
  3. Punzonamiento y flexión hacia arriba en pilares traccionados; si no cabe la armadura superior, NO CUMPLE.
  4. Muros con cohesión en el relleno: grieta de tracción, y presión no menor que 0,25·σ'v (CTE DB SE-C 6.2.5(9)).
  5. Presión total, y no solo la efectiva, al comparar con `q_adm` y `q_Rk`.
  6. Peso del relleno sobre el encepado, que faltaba (`gamma_relleno`).
  7. Fisuración: abertura calculada (EN 1992-1-1 §7.3.4) en vez de las tablas 7.2N y 7.3N; se admite `wk_max` = 0,1 mm.
  8. Separación, hueco libre y diámetro mínimo de las barras dadas.
  9. Un estrato sin datos ya no oculta que otro falle a hundimiento.
  10. Casos que daban error de cálculo en vez de resultado.
  11. Aviso si el terreno definido no llega a la zona de influencia.
  12. Estabilidad global de muros: se buscan también los círculos que solo cortan el talud.
  13. Malla de `losas`: medio pilar por defecto; antes el momento en su cara salía hasta un 20 % bajo.
  14. Deslizamiento con el ángulo de estado crítico, φ'cv o 3/4·φ', sin cohesión (EN 1997-1 §6.5.3(10)).
  15. La patilla solo reduce el anclaje si el recubrimiento pasa de 3Ø.
  16. **Cargas permanentes de distinto origen**: se mayoran por separado (1,35·empuje + 1,00·peso). Campo nuevo `origen`.
  17. ψ2 de la sobrecarga en muros: 0,7 (antes 0,6).
- **Giro de `muros`, un 25 % corto**: se medía con el asiento del terreno en los bordes; ahora, con la zapata rígida, que da la solución
  exacta en el semiespacio. **Cambia resultados**: también sube el asiento.
- **Coeficiente de lo permanente favorable en el hormigón: 0,80** (CTE DB SE Tabla 4.1; antes 1,00). **Cambia resultados.** En el terreno sigue en 1,00,
  el que acompaña a los γR del Anejo de EN 1997-1. Con `gamma_G_fav_hormigon=1.0` se recupera el de EN 1990.
- **Muro en ménsula: las tierras sobre la puntera pesaban con el γ del relleno del trasdós, del lado inseguro si el relleno pesa más.** Ahora
  usan el del terreno de delante. **Cambia resultados.**
- **Factores de talud con drenaje, del lado inseguro** en el término de cohesión y, por encima de unos 18°, en los otros dos. Ahora se toma
  el menor entre los de antes y los del CTE DB SE-C Anejo F. **Cambia resultados.**
- **Punzonamiento de `losas` en pilares de borde y esquina, del lado inseguro**: solo se usaba β = 1,40 o 1,50. Ahora se toma el momento de
  equilibrio respecto al centro del perímetro. **Cambia resultados**: losas con pilares en el borde pueden pasar a NO CUMPLE. El
  ejemplo ha tenido que ganar 1 m de vuelo.
- **`losas`: pilares entre 2d y algo más de 3d del borde contaban como interiores, del lado inseguro.** Ahora son de borde o esquina si abrir el
  perímetro lo acorta (EN 1992-1-1 §6.4.2(4)). **Cambia resultados.** Además, si el punzonamiento de borde o esquina cumple, el resultado
  es INCOMPLETO mientras no se contraste; el ejemplo pasa a INCOMPLETO.
- Las memorias PDF dicen que los factores de talud se han deducido de valores publicados, no de la fórmula original.
- `analysis.mat_foundation`: un ciclo en el despegue se daba siempre por convergido, aunque quedaran muelles traccionados.
- **`services.piles` y `/api/piles/axial`** trataban `layers_qu_kPa` (compresión simple) como cu y daban el doble de resistencia.
  **Cambia resultados**: ahora cu = qu/2; si el dato es cu, usa `layers_cu_kPa`. Tampoco se cuenta ya el terreno bajo la punta.
- **Muro en ménsula (`CantileverWallDesigner`)**, errores del lado inseguro:
  - la sobrecarga sobre el talón ya no cuenta como favorable en deslizamiento y hundimiento; se evalúan todos los casos;
  - Anejo español por defecto (γR;v 2,15 o 1,85 en vez de 1,40; γR;e 2,00). **Cambia resultados**: con `annex=NationalAnnex.EU_RECOMMENDED` se recupera el 1,40;
  - agua: subpresión en la base, empuje de agua en el alzado, nivel delante del muro y peso sumergido;
  - talud: altura del trasdós virtual y cuña de relleno sobre el talón;
  - forma de la zapata: muro indefinido en vez de una faja de 10 m, que daba s_q de hasta 1,2;
  - cohesión en el ancho eficaz, y deslizamiento sin drenaje con cu y el límite 0,4·V;
  - esfuerzos en talón y puntera con cargas y reacción del mismo caso (antes no estaban en equilibrio);
  - `DA2*` era idéntico a `DA2`; ahora aplica los coeficientes a los efectos en hundimiento.
- **`services.walls`** ignoraba la resistencia del hormigón introducida (`f_ck` en vez de `fck`).

- **Instalación**: `pip install foundationcalc` no se podía importar porque numpy no figuraba como dependencia.
- **Despegue biaxial** en `services.footings` y `analysis.base_pressure`: usaban Navier fuera del núcleo y subestimaban q_max
  (4·N/A en vez de 6·N/A con e = L/4 en los dos ejes). Ahora se resuelve el contacto sin tracciones.
- **handcalcs 2** eliminó el decorador que usa `memos.zapata_ec7`: se limita a `<2` y la memoria funciona también sin él.

- **Punzonamiento con momento (EN 1992-1-1 §6.4.4(2), Ec. 6.51).** `punching_shear_check` no admitía momento y usaba el
  β de posición (1,15 en pilar interior); la cadena `foundation_chain_from_etabs` y la página de escritorio conocían la
  excentricidad y la descartaban. Zapata 3 × 3 m, pilar 0,40 m, d = 0,50 m, N = 1000 kN, M = 200 kN·m: 132,9 kPa en u1
  frente a 153,7 kPa (13,5 % del lado inseguro). Ahora acepta `Mx_kNm` / `My_kNm` y aplica en cada perímetro
  β = 1 + k·(M/V_red)·u/W (k de la Tabla 6.1, W del perímetro), nunca por debajo del β de posición. Sin momento el
  resultado es idéntico. Nueva función pública `beta_con_momento`.

## 1.1.0 — 2026-11-01

### Corregido

- `analysis.stress.boussinesq_strip_load_dsigma_z`: faja flexible integrada analíticamente respecto a la distancia al eje; antes la tensión bajo el eje daba 44,8 kPa (0,448·q) en vez de 55,0 kPa (0,550·q de las tablas de Das para z/b = 2) y en el borde 25,0 en vez de 40,9 kPa. Ahora coincide exactamente con la integral numérica de 20 000 cargas lineales.
- `analysis.consolidation.elastic_settlement_rectangle`: factores de influencia de Steinbrenner I_s en esquina y centro corregidos mediante la formulación canónica; antes, para L/B = 2 daba I = 2,14 (centro real 1,53) y para L/B = 5 daba 7,49 (centro real 2,10), sobreestimando los asientos elásticos más de un 250 %.
- `analysis.winkler.gazetas_stiffness` y `dynamics.foundation_impedance.rectangular_footing_impedance`: unificadas las dimensiones de cálculo a semidimensiones L y B consistentes con NIST GCR 12-917-21 Tabla 2-2a y Gazetas (1991); corregido el factor 2 en la impedancia dinámica que provocaba discrepancias entre ambos módulos.
- `design.punching_shear.punching_shear_check`: añadida la cota inferior de resistencia mínima a cortante v_min según EN 1992-1-1 §6.4.4 Eq. 6.47 para cuantías bajas de armadura longitudinal.
- `analysis.pile_capacity.pile_axial_capacity`: el factor de correlación ξ_3 / ξ_4 toma el cociente gobernante `min(R_m;media / ξ_3, R_m;min / ξ_4) = R / max(ξ_3, ξ_4)` con un único perfil ensayado.
- `analysis.earth_pressure.Ka_rankine_inclined`: corregida la evaluación de Rankine con relleno inclinado; antes para taludes inclinados (p. ej. α = 20°) utilizaba el coeficiente plano de 0,3333 en vez de 0,4142.
- `design.retaining_wall.CantileverWallDesigner`:
  - DA1-C2 evalúa el empuje activo con el ángulo de fricción de cálculo minorado `tan(φ_d) = tan(φ)/1,25` y coeficientes de acción A2 (1,0 G, 1,3 Q).
  - DA1-C1 aplica el coeficiente de seguridad γ_Q = 1,50 al empuje originado por la sobrecarga en cabeza.
  - Comprobación de deslizamiento divide por tan(φ_d) y aplica el factor de resistencia γ_R;e / γ_R;h correspondiente.
  - Momentos flectores en talón y puntera evaluados a partir de las presiones trapezoidales efectivas en la base del cimiento.
  - Estado límite de vuelco EQU evaluado desde valores característicos con 0,90 estabilizante y 1,10 / 1,50 desestabilizante.
- `design.combined_footing`:
  - Centroide de la zapata trapezoidal centrado exactamente sobre la línea de acción de la resultante de cargas `P1 + P2` para anular momentos de excentricidad global.
  - Signos de momentos flectores y armadura corregidos, diferenciando la flexión negativa (hogging) en el vano entre pilares del vuelo en los extremos.
- `memos.zapata_corrida`: el dictamen global solo declara «CUMPLE» si todas las comprobaciones analíticas (incluyendo punzonamiento) resultan favorables.
- `services.walls`:
  - `bearing_FS` devolvía un 3,0 fijo («placeholder») que enmascaraba la falta de verificación geotécnica; ahora devuelve `None` explícito indicando que el servicio no evalúa la capacidad portante.
  - Brazos mecánicos de los momentos estabilizadores corregidos, asignando los pesos propios del fuste y del prisma de suelo sobre el talón a sus centros de gravedad reales.
- `codes.aci318_anchorage`: factor de reducción de resistencia φ para acero dúctil a cortante corregido a 0,65 según ACI 318-19 Tabla 17.5.3 (antes 0,75).
- `analysis.seismic.liquefaction_screening`: umbral de finos y golpeo según EN 1998-5 §4.1.4: limo > 35 % y N_1(60) > 20 eximen de análisis con aceleración reducida.
- `analysis.seismic.seismic_thrust`: el incremento dinámico de empuje activo con nivel freático no duplica el peso del agua al calcular la masa acelerada.
- `analysis.seismic_footing`: brazo de palanca para la inercia del bloque de zapata corregido a la mitad del canto `h/2` (antes canto entero `h`).
- `integration.fastsap_bridge`: no genera ni inventa reacciones de apoyo si no son suministradas explícitamente por el modelo exterior.
- `analysis.pile_lateral`: condiciones de contorno en cabeza para diferencias finitas convergentes a la solución analítica BVP de viga de Euler-Bernoulli sobre lecho elástico lineal (Reese en rango elástico).
- `analysis.cpt`: cálculo de tensión vertical total σ_v0 corregido considerando la densidad seca sobre el freático y sumergida bajo el freático; perfiles estratificados inician en la cota de superficie z = 0.
- `analysis.mat_foundation`: formulación de placa de Mindlin sobre muelles de Winkler corregida; contraste analítico con la solución de Hetényi para placa infinita bajo carga puntual y eliminación del patrón de damero numérico en losas gruesas.
- `design.gravity_wall`, `design.mse_wall` y `design.counterfort_wall`: empujes exteriores evaluados con ángulos de cálculo φ_d en conjuntos de parámetros STR/GEO; sobrecargas afectadas por γ_Q.
- `design.diaphragm_wall`: cálculo de fuerzas en puntales y momentos máximos derivados del equilibrio estático estricto respecto al pie o punto de rotación; rechazo explícito de cohesión o freático en métodos que no los modelan analíticamente.
- `design.buoyancy_check`: comprobación de subpresión UPL según EN 1997-1 exige un factor W/U ≥ 1/0,9 = 1,111 (antes bastaba 1,10).
- Versión unificada 1.1.0 en `pyproject.toml`, `foundationcalc.__version__` y la API FastAPI.

### Añadido

- `tests/test_fix_110_correcciones.py`: 37 tests dedicados a verificar cada corrección analítica con su oráculo independiente (integración numérica, soluciones de Hetényi y Das, comprobaciones manuales).
- 30 casos de uso ejecutables en `examples/` que cubren las 6 familias de capacidades del paquete, cada uno contrastado contra oráculos normativos o métodos independientes, con salida capturada en `examples/output/`.
- `tests/test_examples.py`: suite automatizada que ejecuta los 30 ejemplos como subprocesos aislados bajo CI.
- `README.md` reescrito con plantilla estructurada, tabla de capacidades y salidas de ejecución reales.

### Límites documentados (sin cambio de código)

- `services.bearing.bearing_capacity_multilayer`: módulo histórico y deprecado; no combina adecuadamente estratos múltiples para punzonamiento profundo. La calculadora canónica recomendada es `analysis.bearing_capacity`.
- `api.app`: el endpoint `/api/walls/cantilever` devuelve `bearing_FS = null` por diseño y debe complementarse con la verificación de hundimiento de `design.retaining_wall`.
- `design.combined_footing`: limitado a dos columnas alineadas; para baterías de pilares múltiples se requiere modelización como losa continua o viga flotante.
- `analysis.pile_lateral`: diferencias finitas formuladas para sección constante; variaciones bruscas de inercia requieren refinamiento de malla por tramos.
- `analysis.mat_foundation`: el esquema de despegue de Winkler es secante y converge para áreas en contacto mayores al 70 %; despegues severos requieren análisis elastoplástico de contacto.
