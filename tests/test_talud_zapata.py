"""Estabilidad global de zapatas y losas junto a un talud."""
import math

import numpy as np
import pytest

from foundationcalc.zapatas import Accion, Coeficientes, Estrato, TaludFrontal, Zapata, comprobar, dimensionar
from foundationcalc.zapatas.talud import Carga, Seccion, buscar, carga, combinaciones_global, estabilidad_global


def zap(**k):
    return Zapata(**{**dict(Lx=2, Ly=2, h=.5, D=1, pilar_x=.4, pilar_y=.4, estratos=[Estrato(nombre="Limo", espesor=30, gamma=19, phi=30, c=5, E=40)],
                            acciones=[Accion(nombre="G", tipo="G", N=350), Accion(nombre="Q", tipo="Q", psi=(.7, .5, .3), N=120, Vx=20)],
                            talud_frontal=TaludFrontal(beta=20, altura=5, berma=2)), **k})


@pytest.mark.parametrize("beta", [1e-3, 20, 30, 45])
def test_carga_en_faja_sobre_arcilla_sin_peso(beta):
    """Solución exacta de Prandtl junto a la coronación: qu = (2 + π − 2β)·cu. El círculo es una cota superior: hasta un 8 % más
    (en horizontal, el 5,52·cu de Fellenius)."""
    z = zap(D=1e-6, estratos=[Estrato(espesor=300, gamma=1e-6, cu=50)], talud_frontal=TaludFrontal(beta=beta, altura=20),
            coeficientes=Coeficientes(gamma_M_global=1))
    q = buscar(Seccion(z, "+x"), Carga(100, 0, 2, 0), True).F * 2
    exacta = 2 + math.pi - 2 * math.radians(beta)
    assert exacta <= q <= 1.08 * exacta
    if beta < 1:
        assert q == pytest.approx(5.52, abs=0.01)


def test_F_es_el_equilibrio_del_circulo():
    """Bishop por rebanadas escrito aparte, con la carga vertical, la horizontal y dos estratos."""
    z = zap(estratos=[Estrato(espesor=3, gamma=18, phi=30, c=4), Estrato(espesor=30, gamma=20, phi=26, c=8)])
    q = carga(z, combinaciones_global(z)[-1], "+x", 60)
    r = buscar(Seccion(z, "+x"), q, False)
    n, b = 8000, (r.x_entrada - r.x_salida) / 8000
    motor, filas = 0.0, []
    for i in range(n):
        x = r.x_salida + (i + .5) * b
        y = r.yc - math.sqrt(r.R ** 2 - (x - r.xc) ** 2)
        techo = -1.0 if 0 <= x <= 2 else -min(max(-x - 2, 0) * math.tan(math.radians(20)), 5)
        w = 18 * max(techo - max(y, -3), 0) + 20 * max(min(techo, -3) - y, 0) + (q.p if q.x0 <= x <= q.x1 else 0)
        sen = (x - r.xc) / r.R
        motor += w * b * sen
        phi, c = (30, 4) if y > -3 else (26, 8)
        nulo = 0 <= x <= 2 and y > -1
        filas.append((sen, w * b, 0 if nulo else math.tan(math.radians(phi)) / 1.8, 0 if nulo else c * b / 1.8))
    if r.x_entrada > 1e-6:
        motor += q.H * (r.yc + 1) / r.R
    F = 1.0
    for _ in range(60):
        F = sum((c + w * t) / (math.sqrt(1 - s * s) + s * t / F) for s, w, t, c in filas) / motor
    assert r.F == pytest.approx(F, rel=2e-3)


def test_combinaciones_y_carga_a_mano():
    z = zap()
    c = max(combinaciones_global(z), key=lambda c: c.N)
    assert (c.N, c.Vx) == pytest.approx((350 + 1.3 * 120, 1.3 * 20))       # DA-3 con A2
    V = c.N + 100
    e = c.Vx * .5 / V
    q = carga(z, c, "+x", 100)
    assert (q.p, q.x0, q.x1, q.H) == pytest.approx((V / (2 - 2 * e) / 2, 0, 2 - 2 * e, c.Vx / 2))
    assert carga(z, c, "-x", 100)[1:] == pytest.approx((2 * e, 2, -c.Vx / 2))


def test_zapata_junto_al_talud_de_principio_a_fin():
    cerca, lejos = (comprobar(zap(talud_frontal=TaludFrontal(beta=25, altura=8, berma=b, lado="+x")))["global"] for b in (0.0, 6.0))
    assert cerca.aprovechamiento > lejos.aprovechamiento and "+x" in cerca.detalle
    assert cerca.aprovechamiento == pytest.approx(1 / cerca.Rd)
    assert comprobar(zap(talud_frontal=TaludFrontal(beta=25)))["global"].estado.value == "NO COMPROBADO"
    # El lado más desfavorable no puede ser mejor que uno dado
    z = zap(talud_frontal=TaludFrontal(beta=25, altura=8, berma=1))
    peor = estabilidad_global(z, 60)[0].F
    assert peor <= estabilidad_global(z.model_copy(update={"talud_frontal": TaludFrontal(beta=25, altura=8, berma=1, lado="-y")}), 60)[0].F + 1e-3


def test_talud_inestable_por_si_solo():
    """Sin cohesión, un talud con tan β > tan φ'/γM no llega a F = 1 por mucho que se aleje o agrande la zapata."""
    z = zap(estratos=[Estrato(espesor=30, gamma=19, phi=32, E=40)], talud_frontal=TaludFrontal(beta=25, altura=6, berma=5, lado="+x"))
    c, *_ = estabilidad_global(z, 60)
    assert c.F == pytest.approx(math.tan(math.radians(32)) / 1.8 / math.tan(math.radians(25)), rel=0.05)
    with pytest.raises(ValueError, match="estabilidad global"):
        dimensionar(z)


def test_losa_junto_al_talud():
    from foundationcalc.losas import Apoyo, CargaApoyo, Hipotesis, Losa, comprobar_losa

    l = Losa(Lx=6, Ly=6, h=.6, D=1, ks=2e4, malla=.6, estratos=[Estrato(espesor=30, gamma=19, phi=32, c=10, E=50)],
             apoyos=[Apoyo(nombre="A", x=3, y=3, bx=.5, by=.5)], talud_frontal=TaludFrontal(beta=15, altura=5, berma=3, lado="-x"),
             hipotesis=[Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo="A", N=900)])])
    c = comprobar_losa(l)["global"]
    assert c.estado.value == "CUMPLE" and 0.3 < c.aprovechamiento < 1
