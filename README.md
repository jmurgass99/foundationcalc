# foundationcalc

**Español** · [English](README.en.md)

Diseño de cimentaciones en Python: EN 1997-1, EN 1992-1-1, ACI 318, zapatas, muros, pilotes y losas.

[![CI](https://github.com/jmurgass99/foundationcalc/actions/workflows/ci.yml/badge.svg)](https://github.com/jmurgass99/foundationcalc/actions/workflows/ci.yml)
[![Licencia: MIT](https://img.shields.io/badge/licencia-MIT-green)](LICENSE)

## Qué hace

- Capacidad portante según EN 1997-1 Anexo D (enfoques DA1, DA2 y DA3, drenada y no drenada) y presiones de contacto con despegue.
- Asientos elásticos (Steinbrenner) y consolidación 1D de Terzaghi; correlaciones CPT y SPT.
- Flexión de zapatas y punzonamiento biaxial según Eurocódigo 2 y ACI 318-19.
- Zapatas combinadas y centradoras, zapatas para grúas torre, muros en ménsula, de sótano y de gravedad, y pilotes.
- Comprobación sísmica de zapatas y de muros en ménsula (EN 1998-5) y teoría en [`docs/theory/`](docs/theory).

## Instalación

```bash
pip install git+https://github.com/jmurgass99/foundationcalc.git
```

Extras opcionales: `numeric` (numpy, scipy, pandas) y `plot` (matplotlib, plotly).

## Uso diario: zapatas aisladas

Calcula zapatas según EN 1997-1 (DA-2, Anejo Nacional español) y EN 1992-1-1: combina las acciones, comprueba terreno y
hormigón, elige dimensiones y armado, y escribe la memoria en PDF.

Página web local:

```bash
pip install "foundationcalc[dashboard] @ git+https://github.com/jmurgass99/foundationcalc.git"
foundationcalc-dashboard
```

La pestaña «Cuadro de zapatas» calcula una obra entera con una sola tabla, que se puede corregir en la propia página.

Sin navegador, con esa misma tabla en un CSV (separado por «;», con coma decimal):

```bash
foundationcalc-zapatas proyecto.json --csv pilares.csv --plantilla   # crea los dos ficheros de ejemplo
foundationcalc-zapatas proyecto.json --csv pilares.csv --pdf memoria.pdf --salida zapatas.csv
```

El JSON lleva lo común (terreno, materiales, coeficientes) y la tabla, lo de cada pilar:

| Columnas | Contenido |
| --- | --- |
| `pilar`, `nombre`, `tipo`, `N` | Obligatorias. Una fila por acción; `tipo` es G, Q, ELU, EQU, ELS-car o ELS-cp |
| `categoria`, `origen`, `grupo`, `Mx`, `My`, `Vx`, `Vy` | Resto de la acción |
| `pilar_x`, `pilar_y`, `Lx`, `Ly`, `h`, `D`, `exc_x`, `exc_y` | Medidas en m. En una fila propia del pilar, sin acción, o en cualquiera de las suyas |
| `armado_x`, `armado_y`, `armado_sup_x`, `armado_sup_y` | `Ø16 c/200 mm`, `Ø16c/20` o `7Ø16 c/25 cm`. Sin unidad, menos de 50 son centímetros |
| `pendiente` | Lo que falta por saber de esa zapata. Mientras tenga texto, el resultado no puede ser CUMPLE |

Las zapatas que traen `Lx`, `Ly` y `h` se comprueban tal cual; las demás se dimensionan. `--dimensionar` y `--solo-comprobar` lo
cambian para todas. Lo que la tabla deja vacío sale del JSON; si tampoco está ahí el armado, lo propone el programa y el cuadro lo dice.

El resultado es CUMPLE, NO CUMPLE o INCOMPLETO. Es INCOMPLETO cuando falta un dato (por ejemplo, el módulo E para el
asiento): esa comprobación no se da por buena. Supone pilar centrado y situación persistente; el resto de hipótesis va al
final de cada memoria y en [docs/LIMITACIONES.md](docs/LIMITACIONES.md).

### Con la NSR-10 (Colombia)

En la página web se elige en «Norma». En la línea de órdenes, la norma va en el JSON y la plantilla se pide con `--norma`:

```bash
foundationcalc-zapatas proyecto.json --csv columnas.csv --plantilla --norma NSR-10
```

Las acciones se dan sin mayorar, con `tipo` D, L, Lr, Gr, Le, W o E, y el programa genera las combinaciones de B.2.3 y B.2.4 (Decreto 092
de 2011). `E` son las fuerzas sísmicas ya reducidas (Fs/R). En `W`, `servicio` es la relación entre el viento de servicio y el de
resistencia. El refuerzo se escribe con las barras del C.3.5: `12 No. 4 c/190 mm` o `#5@20`. Comprueba capacidad portante (Título H o la
admisible del estudio), volcamiento, deslizamiento, asentamiento, cortante en una y dos direcciones, flexión, refuerzo mínimo, desarrollo y
aplastamiento, y dimensiona. Sin fuerzas sísmicas o sin descartar la licuación, el resultado es INCOMPLETO.

### Reacciones de ETABS o SAP2000

Exporta a Excel la tabla «Joint Reactions» (y «Base Reactions», con la que se comprueba la suma) y:

```bash
pip install -e ".[etabs]"
foundationcalc-zapatas proyecto.json --etabs reacciones.xlsx --hipotesis hipotesis.csv   # crea hipotesis.csv con los casos del modelo
# rellena la columna «tipo» de cada caso y repite; con --csv se dan las medidas y el armado de las zapatas
foundationcalc-zapatas proyecto.json --etabs reacciones.xlsx --hipotesis hipotesis.csv --csv medidas.csv --cuadro cuadro.csv --pdf memoria.pdf
```

- `tipo` es el mismo del cuadro (G, Q, ELU… o D, L, W, E, resistencia…), `omitir` o, con Eurocódigo, `sismo`, que deja el resultado INCOMPLETO.
  Un caso sin tipo, o que falte en algún apoyo, también. Una combinación del modelo no puede entrar como acción: se mayoraría dos veces.
- Las unidades son las de la tabla. Signos: `N = FZ`, `Vx = −FX`, `Vy = −FY`, `Mx = +MX`, `My = −MY`, porque la tabla da la reacción sobre la
  estructura y no la carga sobre la zapata. Los lados `Lx` y `Ly` son paralelos a los ejes globales del modelo.
- En las envolventes y los espectros se pierde qué esfuerzos son simultáneos: se prueban todas las combinaciones de máximos y mínimos,
  del lado seguro. Con la NSR-10, los espectros de cada dirección se combinan al 100 % y al 30 %, y `factor` admite 1/R si no están reducidos.

En la página web está en «Cuadro de zapatas», con el origen «Reacciones de ETABS o SAP2000».

## Muros en ménsula

La misma página web comprueba muros en ménsula: vuelco, deslizamiento, hundimiento, estabilidad global, asiento y armado,
con memoria en PDF. Desde Python:

```python
from foundationcalc.muros import Estrato, Muro, comprobar_muro, memoria_muro_pdf

r = comprobar_muro(Muro(
    H=5.0, e_coronacion=0.30, e_base=0.50, puntera=1.0, talon=3.0, canto=0.60, tierras_puntera=0.40, sobrecarga=10,
    relleno=Estrato(espesor=6, gamma=19, phi=30), tipo_relleno="granular",
    estratos=[Estrato(nombre="Grava", espesor=15, gamma=20, phi=35, E=50)]))
print(r.estado, [a.texto for a in r.armados])
open("muro.pdf", "wb").write(memoria_muro_pdf(r))
```

## Pilotes

La página web también comprueba pilotes con encepado rígido y busca la longitud necesaria. Desde Python:

```python
from foundationcalc.pilotes import Accion, EstratoPilote, Pilotaje, dimensionar_longitud, memoria_pilotes_pdf

r = dimensionar_longitud(Pilotaje(
    D=0.60, L=14, ejecucion="lodos", nx=2, ny=2, sx=1.8, sy=1.8, pilar_x=0.6, pilar_y=0.6, canto=1.30, prof_base=1.5, fck=30,
    estratos=[EstratoPilote(nombre="Arcilla", espesor=11, gamma=19, cu=60, phi=24, E=15),
              EstratoPilote(nombre="Grava", espesor=20, gamma=20, phi=36, E=60, nh=10)],
    acciones=[Accion(nombre="G", tipo="G", N=2400, My=80), Accion(nombre="Q", tipo="Q", categoria="oficinas", N=900)]))
print(r.estado, r.pilotaje.L, [a.texto for a in r.armados])
open("pilotes.pdf", "wb").write(memoria_pilotes_pdf(r))
```

## Losas de cimentación

Losa rectangular con pilares y muros. Se arma con la envolvente de varios módulos de balasto y de un medio elástico por estratos. El ejemplo de la página web, desde Python:

```python
from foundationcalc.losas import comprobar_losa, memoria_losa_pdf
from foundationcalc.losas.ejemplo import EJEMPLO

r = comprobar_losa(EJEMPLO)
print(r.estado, r.base_inferior, [z.texto for z in r.refuerzos])
open("losa.pdf", "wb").write(memoria_losa_pdf(r))
```

## Ejemplo

Comprobación sísmica de una zapata de 4 × 4 × 0,8 m a 1,2 m de profundidad sobre arena (φ = 34°), con N = 990 kN, H = 100 kN y M = 200 kN·m:

```python
from foundationcalc import Column, Concrete, RectangularFoundation, SoilLayer, SoilType
from foundationcalc.analysis.seismic_footing import SeismicAction, seismic_footing_check

B, t, D = 4.0, 0.8, 1.2
zapata = RectangularFoundation(length=B * 1000, width=B * 1000, thickness=t * 1000, embedment_depth=D * 1000)
pilar = Column(length=500, width=500, pos_x=B * 500, pos_y=B * 500)
arena = SoilLayer(name="arena", thickness=10, soil_type=SoilType.COHESIONLESS,
                  friction_angle=34.0, unit_weight=19.0)

r = seismic_footing_check(zapata, pilar, 990.0, 100.0, 200.0, arena, Concrete(fck=30),
                          SeismicAction(a_g=0.20, S=1.15))
print(round(r.bearing_utilization, 2), round(r.sliding_utilization, 2), round(r.overturning_utilization, 2))
# 0.73 0.25 0.12
```

Más casos en [`examples/`](examples).

## Qué no hace

- Estabilidad global de taludes por dovelas: usa [slipcircle](https://github.com/jmurgass99/slipcircle).
- Modelos geotécnicos tridimensionales elastoplásticos con discontinuidades o flujo transitorio de agua (PLAXIS, FLAC).
- Pilotes en roca con fracturación compleja o socavación hidráulica dinámica sin estudios específicos.
- Interacción suelo-estructura con degradación cíclica no lineal sin calibración experimental.

El detalle está en [docs/LIMITACIONES.md](docs/LIMITACIONES.md).

## Pruebas

```bash
pip install -e ".[test]"
pytest -q
```

## Licencia

MIT. Ver [LICENSE](LICENSE). Autor: [Jesús Murgas](https://github.com/jmurgass99).
