"""Sección circular de hormigón armado: flexocompresión y cortante (EN 1992-1-1 §6.1, §6.2, §9.8.5)."""

from __future__ import annotations

import math
from functools import cached_property
from typing import Optional

import numpy as np

from .modelo import ArmadoPilote, Pilotaje

DIAMETROS = (12, 16, 20, 25, 32)
CERCO = 8.0
ES = 200000.0


def diametro_calculo(p: Pilotaje) -> float:
    """m, EN 1992-1-1 §2.3.4.2(2): reducción en pilotes hormigonados en el terreno."""
    if p.ejecucion == "hincado":
        return p.D
    return p.D - 0.02 if p.D < 0.4 else 0.95 * p.D if p.D <= 1.0 else p.D - 0.05


def fcd(p: Pilotaje) -> float:
    """MPa. In situ: γc·kf y fck ≤ 35 MPa (AN/UNE-EN 1997-1 AN.4.1.2)."""
    g = p.g
    if p.ejecucion == "hincado":
        return g.alpha_cc * p.fck / g.gamma_c
    return g.alpha_cc * min(p.fck, 35.0) / (g.gamma_c * g.kf)


class Seccion:
    def __init__(self, p: Pilotaje, a: ArmadoPilote):
        self.p, self.a = p, a
        self.d = diametro_calculo(p) * 1000                                  # mm
        self.fcd, self.fyd = fcd(p), p.fyk / p.g.gamma_s_acero
        self.As = a.n * math.pi * a.diametro ** 2 / 4
        self.cerco = max(CERCO, a.diametro / 4)
        # La jaula se coloca según el diámetro nominal
        self.rs = p.D * 500 - p.recubrimiento - self.cerco - a.diametro / 2

    @cached_property
    def curvas(self) -> list[tuple[np.ndarray, np.ndarray]]:
        return [self._curva(giro) for giro in (0.0, math.pi / self.a.n)]

    @property
    def libre(self) -> float:
        """Separación libre entre barras, mm."""
        return 2 * self.rs * math.sin(math.pi / self.a.n) - self.a.diametro

    @property
    def entre_ejes(self) -> float:
        """Separación entre ejes medida en el perímetro de la jaula, mm."""
        return 2 * math.pi * self.rs / self.a.n

    @property
    def As_min(self) -> float:
        """mm². Envolvente del Anejo español (0,1·Ac·fcd/fyd) y de la Tabla 9.6N."""
        Ac = self.p.A * 1e6
        tabla = 0.005 * Ac if Ac <= 0.5e6 else 2500.0 if Ac <= 1e6 else 0.0025 * Ac
        return max(0.1 * Ac * self.p.fck / self.p.g.gamma_c / self.fyd, tabla)

    def _curva(self, giro: float) -> tuple[np.ndarray, np.ndarray]:
        """(N, M) en kN y kN·m al variar la fibra neutra; compresión positiva."""
        R, fck = self.d / 2, min(self.p.fck, 50.0)
        y = (np.arange(120) + 0.5) / 120 * 2 * R - R                        # fibras, desde la más traccionada
        dA = 2 * np.sqrt(R ** 2 - y ** 2) * 2 * R / 120
        ys = self.rs * np.cos(giro + 2 * math.pi * np.arange(self.a.n) / self.a.n)
        Ab = self.As / self.a.n
        h = 2 * R
        x = np.concatenate([np.geomspace(1e-3, 1, 120) * h, np.geomspace(1.001, 50, 60) * h])[:, None]
        eu, ec2 = 0.0035, 0.002
        # Pivotes: 3,5 ‰ en el borde si la fibra neutra está dentro; 2 ‰ a 3/7·h si está fuera
        curv = np.where(x <= h, eu / x, ec2 / (x - 3 / 7 * h))
        # y crece hacia el borde comprimido (y = R)
        ec = curv * (x - (R - y[None, :]))
        es = curv * (x - (R - ys[None, :]))
        r = np.clip(ec / ec2, 0, 1)
        sc = self.fcd * (1 - (1 - r) ** 2)
        ss = np.clip(es * ES, -self.fyd, self.fyd) - np.where(es > 0, self.fcd * (1 - (1 - np.clip(es / ec2, 0, 1)) ** 2), 0)
        N = (sc * dA).sum(1) + (ss * Ab).sum(1)
        M = (sc * dA * y).sum(1) + (ss * Ab * ys).sum(1)
        N = np.concatenate([[-self.As * self.fyd], N]) / 1e3
        M = np.concatenate([[0.0], M]) / 1e6
        o = np.argsort(N)
        return N[o], M[o]

    @property
    def N_max(self) -> float:
        return min(float(n[-1]) for n, _ in self.curvas)

    @property
    def N_min(self) -> float:
        return -self.As * self.fyd / 1e3

    def MRd(self, N: float) -> float:
        """kN·m para el axil ``N`` (kN, compresión positiva); 0 si el axil no cabe."""
        if N >= self.N_max or N <= self.N_min:
            return 0.0
        return max(min(float(np.interp(N, n, m)) for n, m in self.curvas), 0.0)

    def aprovechamiento(self, N: float, M: float) -> float:
        """Con excentricidad mínima de D/30 ≥ 20 mm en compresión (§6.1(4))."""
        if N > 0:
            M = max(M, N * max(self.d / 30, 20.0) / 1000)
            u_n = N / self.N_max
        else:
            u_n = N / self.N_min
        m = self.MRd(N)
        return max(u_n, M / m if m > 0 else (math.inf if M > 1e-9 else u_n))

    def cortante(self, V: float, N: float) -> tuple[float, float, float]:
        """(VRd,c kN, VRd,max kN, Asw/s necesaria mm²/m). Sección equivalente bw = 0,8·d_pil y d = r + 2·rs/π."""
        bw, d = 0.8 * self.d, self.d / 2 + 2 * self.rs / math.pi
        fck = min(self.p.fck, 35.0) if self.p.ejecucion != "hincado" else self.p.fck
        gc = self.p.g.gamma_c * (1.0 if self.p.ejecucion == "hincado" else self.p.g.kf)
        k = min(1 + math.sqrt(200 / d), 2.0)
        rho = min(self.As / 2 / (bw * d), 0.02)
        v = max(0.18 / gc * k * (100 * rho * fck) ** (1 / 3), 0.035 * k ** 1.5 * math.sqrt(fck))
        scp = min(N, 0.0) * 1e3 / (self.p.A * 1e6)                         # solo se cuenta si es tracción
        Vc = max(v + 0.15 * scp, 0.0) * bw * d / 1e3
        z = 0.9 * d
        Vmax = bw * z * 0.6 * (1 - fck / 250) * self.fcd / 2 / 1e3         # θ = 45°
        fywd = min(self.fyd, 400.0)
        asw = 0.0 if V <= Vc else V * 1e3 / (0.85 * z * fywd) * 1e3        # 0,85: cerco circular
        return Vc, Vmax, asw


def elegir(p: Pilotaje, cumple) -> Optional[ArmadoPilote]:
    """Armado de menor área, con al menos 6 barras y separación en regla, que verifica ``cumple(seccion)``."""
    for _, phi, n in sorted((n * phi ** 2, phi, n) for phi in DIAMETROS for n in range(6, 41)):
        s = Seccion(p, ArmadoPilote(n=n, diametro=phi))
        if s.rs > 0 and s.As >= s.As_min and s.libre >= 80 and s.entre_ejes <= 200 and cumple(s):
            return s.a
    return None
