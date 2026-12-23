"""Placa de Mindlin (MITC4) sobre terreno elástico sin tracciones.

El terreno se representa por la presión, constante en cada elemento, y el
asiento medio del elemento. Dos modelos: balasto (Winkler) y medio elástico
estratificado (tensiones de Boussinesq y ε = Δσz/E), que sí transmite asiento
de unas zonas a otras.
"""

from __future__ import annotations

import math

import numpy as np

from ..analysis.mat_foundation import _GP2, _element_stiffness_plate, _shape_q4

NU = 0.2


def _esquina(a, b, z: float):
    """σz/q bajo la esquina de un rectángulo a × b (Boussinesq). Impar en a y en b, así que vale por superposición con signo."""
    R = np.sqrt(a * a + b * b + z * z)
    return (np.arctan(a * b / (z * R)) + a * b * z / R * (1 / (a * a + z * z) + 1 / (b * b + z * z))) / (2 * math.pi)


def tension_rectangulo(x, y, dx: float, dy: float, z: float):
    """σz/q a profundidad z en (x, y) respecto al centro de un rectángulo dx × dy uniformemente cargado."""
    x1, x0, y1, y0 = x + dx / 2, x - dx / 2, y + dy / 2, y - dy / 2
    return _esquina(x1, y1, z) - _esquina(x0, y1, z) - _esquina(x1, y0, z) + _esquina(x0, y0, z)


def flexibilidad(nx: int, ny: int, dx: float, dy: float, capas: list[tuple[float, float, float]]) -> np.ndarray:
    """Asiento (m) del centro del elemento i por 1 kPa en el elemento j. ``capas``: (techo, base, E en kPa) bajo la losa."""
    X, Y = np.meshgrid(np.arange(nx) * dx, np.arange(ny) * dy)
    f = np.zeros((ny, nx))
    for techo, base, E in capas:
        z = techo
        while z < base - 1e-9:
            paso = min(max(0.1 * z, 0.05 * min(dx, dy)), base - z)
            f += tension_rectangulo(X, Y, dx, dy, z + paso / 2) * paso / E
            z += paso
    i, j = np.divmod(np.arange(nx * ny), nx)
    return f[np.abs(i[:, None] - i[None, :]), np.abs(j[:, None] - j[None, :])]


class Placa:
    """Matrices de la placa libre, con los giros eliminados."""

    def __init__(self, Lx: float, Ly: float, h: float, E: float, nx: int, ny: int):
        from scipy.sparse import coo_matrix, csc_matrix
        from scipy.sparse.linalg import splu

        self.Lx, self.Ly, self.nx, self.ny, self.E = Lx, Ly, nx, ny, E
        self.dx, self.dy = dx, dy = Lx / nx, Ly / ny
        self.a = dx * dy
        self.nn, self.ne = (nx + 1) * (ny + 1), nx * ny
        c = E * h ** 3 / (12 * (1 - NU ** 2))
        self.Db = Db = c * np.array([[1, NU, 0], [NU, 1, 0], [0, 0, (1 - NU) / 2]])
        Ds = 5 / 6 * E / (2 * (1 + NU)) * h
        i, j = np.divmod(np.arange(self.ne), nx)
        n0 = i * (nx + 1) + j
        self.nodos = np.stack([n0, n0 + 1, n0 + nx + 2, n0 + nx + 1], axis=1)
        self.xc, self.yc = (j + 0.5) * dx, (i + 0.5) * dy
        coords = np.array([[0, 0], [dx, 0], [dx, dy], [0, dy]], float)
        Ke = _element_stiffness_plate(coords, Db, Ds)
        # Orden global: todos los w y después los giros
        glob = np.empty((self.ne, 12), int)
        glob[:, 0::3] = self.nodos
        glob[:, 1::3] = self.nn + 2 * self.nodos
        glob[:, 2::3] = self.nn + 2 * self.nodos + 1
        nd = 3 * self.nn
        K = coo_matrix((np.tile(Ke.ravel(), self.ne), (np.repeat(glob, 12, axis=1).ravel(), np.tile(glob, 12).ravel())),
                       shape=(nd, nd)).tocsc()
        nn = self.nn
        Kwt, Kww = K[:nn, nn:], K[:nn, :nn]
        self.G = -splu(csc_matrix(K[nn:, nn:])).solve(Kwt.T.toarray())       # giros = G·w
        self.S = Kww.toarray() + Kwt @ self.G
        self.S = (self.S + self.S.T) / 2
        # Momentos y cortantes en el centro de cada elemento
        _, dN = _shape_q4(0, 0)
        d = np.linalg.solve(dN @ coords, dN)
        Bb, Bs = np.zeros((3, 12)), np.zeros((2, 12))
        for k in range(4):
            Bb[0, 3 * k + 2], Bb[1, 3 * k + 1] = d[0, k], -d[1, k]
            Bb[2, 3 * k + 1], Bb[2, 3 * k + 2] = -d[0, k], d[1, k]
            Bs[0, 3 * k], Bs[0, 3 * k + 2] = d[0, k], 0.25
            Bs[1, 3 * k], Bs[1, 3 * k + 1] = d[1, k], -0.25
        BE = np.vstack([Db @ Bb, Ds * Bs])
        filas = np.arange(5 * self.ne).reshape(self.ne, 5)
        B = coo_matrix((np.tile(BE.ravel(), self.ne), (np.repeat(filas, 12, axis=1).ravel(), np.tile(glob, 5).ravel())),
                       shape=(5 * self.ne, nd)).tocsr()
        self.B = B[:, :nn].toarray() + B[:, nn:] @ self.G                    # (Mx, My, Mxy, Qx, Qy) = B·w
        self.T = coo_matrix((np.full(4 * self.ne, 0.25), (np.repeat(np.arange(self.ne), 4), self.nodos.ravel())),
                            shape=(self.ne, nn)).toarray()                   # w medio del elemento

    def uniforme(self) -> np.ndarray:
        """Fuerzas nodales de 1 kPa en toda la losa."""
        return self.T.sum(axis=0) * self.a

    def interpolar(self, x, y) -> np.ndarray:
        """Funciones de forma en los puntos dados: matriz (puntos, nodos)."""
        x, y = np.atleast_1d(x).astype(float), np.atleast_1d(y).astype(float)
        j = np.clip((x / self.dx).astype(int), 0, self.nx - 1)
        i = np.clip((y / self.dy).astype(int), 0, self.ny - 1)
        u, v = x / self.dx - j, y / self.dy - i
        N = np.zeros((len(x), self.nn))
        for k, p in enumerate(((1 - u) * (1 - v), u * (1 - v), u * v, (1 - u) * v)):
            N[np.arange(len(x)), self.nodos[i * self.nx + j, k]] += p
        return N

    def interpolar_centros(self, x, y) -> np.ndarray:
        """Interpolación bilineal entre centros de elemento: matriz (puntos, elementos). Constante junto al borde."""
        u = np.clip(np.asarray(x) / self.dx - 0.5, 0, self.nx - 1)
        v = np.clip(np.asarray(y) / self.dy - 0.5, 0, self.ny - 1)
        j, i = np.minimum(u.astype(int), self.nx - 2), np.minimum(v.astype(int), self.ny - 2)
        u, v = u - j, v - i
        N = np.zeros((len(u), self.ne))
        for di, dj, f in ((0, 0, (1 - u) * (1 - v)), (0, 1, u * (1 - v)), (1, 1, u * v), (1, 0, (1 - u) * v)):
            N[np.arange(len(u)), (i + di) * self.nx + j + dj] += f
        return N

    def huella(self, x: float, y: float, bx: float, by: float, N: float, Mx: float, My: float) -> np.ndarray:
        """Fuerzas nodales de N, Mx (hacia +Y) y My (hacia +X), repartidos linealmente en la huella."""
        mx = max(8, 2 * math.ceil(bx / self.dx * 2))
        my = max(8, 2 * math.ceil(by / self.dy * 2))
        ux, uy = np.meshgrid((np.arange(mx) + 0.5) / mx - 0.5, (np.arange(my) + 0.5) / my - 0.5)
        ux, uy = ux.ravel() * bx, uy.ravel() * by
        p = np.full(ux.size, N / ux.size) + My * ux / np.sum(ux ** 2) + Mx * uy / np.sum(uy ** 2)
        return p @ self.interpolar(x + ux, y + uy)


class Suelo:
    """Un modelo de terreno acoplado a la placa. ``k``: rigidez entre elementos (fuerza por asiento)."""

    def __init__(self, nombre: str, placa: Placa, k: np.ndarray):
        from scipy.linalg import cho_factor, cho_solve

        self.nombre, self.placa, self.k = nombre, placa, k
        T = placa.T
        kT = k @ T
        self._sol = lambda F: cho_solve(fac, F)
        fac = cho_factor(placa.S + T.T @ kT)
        self.kT = kT
        self.Kg = self._sol(kT.T)                   # w por unidad de separación en cada elemento, con signo cambiado
        self.H = k - kT @ self.Kg
        self.H = (self.H + self.H.T) / 2

    @classmethod
    def balasto(cls, nombre: str, placa: Placa, ks) -> "Suelo":
        """``ks``: un valor, o uno por elemento."""
        return cls(nombre, placa, np.diag(np.broadcast_to(np.asarray(ks, float), placa.ne) * placa.a))

    @classmethod
    def elastico(cls, nombre: str, placa: Placa, F: np.ndarray) -> "Suelo":
        k = np.linalg.inv(F) * placa.a
        return cls(nombre, placa, (k + k.T) / 2)

    def lineal(self, F: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(w nodal, fuerza del terreno por elemento) con contacto bilateral. Admite varias columnas de carga."""
        w = self._sol(F)
        return w, self.kT @ w

    def contacto(self, w: np.ndarray, f: np.ndarray) -> tuple[np.ndarray, np.ndarray, bool]:
        """Corrige la solución lineal para que no haya tracciones: separación g ≥ 0 donde la fuerza es nula.

        Problema complementario f + H·g ≥ 0, g ≥ 0, f'·g = 0, por conjunto activo. Devuelve False si no
        hay equilibrio posible (la losa se levanta o vuelca) o no converge.
        """
        tol = 1e-6 * max(np.abs(f).max(), 1e-9)
        if f.min() >= -tol:
            return w, f, True
        if f.sum() <= 0:
            return w, f, False
        r = f < -tol
        for _ in range(80):
            if r.all():
                return w, f, False
            idx = np.flatnonzero(r)
            try:
                gr = np.linalg.solve(self.H[np.ix_(idx, idx)], -f[idx])
            except np.linalg.LinAlgError:
                return w, f, False
            f2 = f + self.H[:, idx] @ gr
            nuevo = f2 < -tol
            nuevo[idx] = gr > 0
            if np.array_equal(nuevo, r):
                f2[idx] = 0.0
                # Sin equilibrio posible, H es casi singular y la solución no conserva la resultante
                p = self.placa
                brazos = np.stack([np.ones(p.ne), p.xc / p.Lx, p.yc / p.Ly])
                ok = bool(np.abs(brazos @ (f2 - f)).max() <= 1e-4 * f.sum())
                return w - self.Kg[:, idx] @ gr, f2, ok
            r = nuevo
        return w, f, False
