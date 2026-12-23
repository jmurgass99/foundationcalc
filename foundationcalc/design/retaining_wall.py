"""End-to-end design of a cantilever retaining wall per Eurocode 7 & Eurocode 2.

Diferenciación Arquitectónica de Dominio:
  - Este módulo es el motor canónico autorizado para DISEÑO RIGUROSO EUROCÓDIGO 7
    (enfoques DA1/1, DA1/2, estratigrafía multicapa, empujes activos/pasivos/en reposo,
    capacidad portante por ancho efectivo de Meyerhof/Hansen/Vesic y dimensionado
    estructural EC2 en base, puntera y talón).
  - Para predimensionado expedito por formulación cerrada de Rankine con factores
    globales de seguridad, el motor ligero correspondiente es
    `fastsap.codes.retaining_wall.design_cantilever_wall`.

Handles all the checks for a T-shaped cantilever wall:

1. Geometry validation and self-weight assembly.
2. Earth-pressure thrust (active + surcharge + water) on a notional
   vertical plane through the back of the heel — the "virtual back".
3. Sliding, overturning and middle-third (EQU) checks.
4. Bearing capacity verification (effective-width method) — delegated to
   `analysis.bearing_capacity`.
5. Structural checks at the **stem base**, **heel** and **toe** —
   producing bending moments and shears per metre run for EC2 design.

Sign convention: x measured from the toe (front face of the wall);
positive moments cause tension at the inner face (stem) / top (heel) /
bottom (toe). All loads per metre run of wall length.

Load cases (persistent situation). The surcharge may act only behind the heel
or also on top of it; weights and base uplift take their favourable or
unfavourable factor. All combinations are evaluated and each check reports the
worst one, with the structural forces in equilibrium inside each case.

NOT checked here: global (overall) stability, settlement, reinforcement,
seismic action and the shear key. `RetainingWallCheck.avisos` says so.

Theory: docs/theory/06_retaining_walls.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from itertools import product
from typing import List, Optional, Tuple

from pydantic import BaseModel, Field, model_validator

from ..analysis.bearing_capacity import (
    BearingCapacityFormula,
    drained_bearing_capacity,
    design_slope_factors,
    undrained_bearing_capacity,
)
from ..analysis.earth_pressure import (
    Ka_coulomb,
    Ka_rankine_inclined,
    passive_thrust,
)
from ..codes.eurocode7 import DesignApproach, LimitState, NationalAnnex, get_partial_factors
from ..core.geometry import RectangularFoundation
from ..core.material import Concrete
from ..core.soil import SoilLayer


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

class CantileverWallGeometry(BaseModel):
    """T-shaped cantilever retaining wall geometry (per metre run).

    All dimensions in metres. The wall is assumed vertical (β = 90°).

           |‾‾‾| ← top of stem (thickness `stem_top`)
           |   |
           |   |
           |   | H (total height above base level)
           |   |
           |___|________ ← top of base slab
           |             |
        ___|_____________|__________
        ←  toe → ← stem → ←  heel  →   (widths)
                     ↑ base slab thickness `base_thickness`
    """

    H: float = Field(..., gt=0, description="Total height of stem above base slab top, m")
    stem_top: float = Field(..., gt=0.05, description="Stem thickness at top, m")
    stem_bottom: float = Field(..., gt=0.05, description="Stem thickness at base, m")
    toe: float = Field(..., ge=0, description="Toe length (in front of stem), m")
    heel: float = Field(..., ge=0, description="Heel length (behind stem), m")
    base_thickness: float = Field(..., gt=0, description="Base slab thickness, m")
    embedment_front: float = Field(0.8, ge=0, description="Soil depth above the toe, m")
    key_depth: float = Field(0.0, ge=0, description="Optional shear key under the base, m")

    @property
    def B(self) -> float:
        """Total base slab width = toe + stem_bottom + heel (m)."""
        return self.toe + self.stem_bottom + self.heel

    @property
    def H_total(self) -> float:
        """Total height from base bottom to top of stem (m)."""
        return self.H + self.base_thickness

    @property
    def x_back_of_heel(self) -> float:
        """X-coordinate of the back of the heel, measured from the toe (m)."""
        return self.B

    @model_validator(mode="after")
    def _check_consistency(self):
        if self.stem_bottom < self.stem_top:
            raise ValueError("stem_bottom must be ≥ stem_top (taper inward only)")
        if self.B < 0.5:
            raise ValueError("Base width too small (< 0.5 m)")
        return self


# ---------------------------------------------------------------------------
# Load case
# ---------------------------------------------------------------------------

class RetainingWallLoading(BaseModel):
    """All actions acting on the retaining wall.

    The active thrust on a cantilever wall is computed on a **virtual
    vertical plane** through the back of the heel. Two analyses are
    standard:

    - **Rankine** on the virtual back (recommended for cantilever walls
      with a heel ≥ H·tan(45 − φ/2)). The thrust direction follows the
      backfill slope (δ_virtual = α).
    - **Coulomb on the actual stem back** (used when the heel is too
      short to develop a Rankine zone). The thrust acts inclined at δ_w
      relative to the back face normal.

    Use `analysis_method` to choose.

    `delta_over_phi` is ONLY used when `analysis_method = "coulomb"` and
    represents the wall-soil friction on the actual stem back.
    """

    backfill: SoilLayer
    foundation_soil: SoilLayer
    surcharge_q: float = Field(0.0, ge=0, description="Uniform surcharge on backfill, kN/m²")
    water_height: float = Field(0.0, ge=0,
        description="Water level in the backfill above the base underside, m (0 = drained)")
    water_height_front: float = Field(0.0, ge=0,
        description="Water level in front of the wall above the base underside, m")
    water_depth_below_base: Optional[float] = Field(None, ge=0,
        description="Depth of the water table under the base, m, when water_height = 0")
    front_unit_weight: Optional[float] = Field(None, gt=0,
        description="Unit weight of the soil beside the base; None = foundation_soil")
    backfill_slope_deg: float = Field(0.0, ge=-30, le=30,
        description="Backfill slope angle α (deg). Used as δ on the virtual "
                    "back in Rankine analysis.")
    drained_design: bool = Field(True, description="Use drained shear strength")
    analysis_method: str = Field(
        "rankine_virtual_back",
        description="'rankine_virtual_back' (default) or 'coulomb_actual_back'",
    )
    # Kept for backwards compatibility (deprecated):
    use_coulomb: bool = Field(
        True, description="DEPRECATED — use `analysis_method` instead",
    )
    delta_over_phi: float = Field(2.0 / 3.0, ge=0, le=1,
        description="δ/φ' on the actual stem back (Coulomb method only)")

    @property
    def gamma_w(self) -> float:
        return 9.81  # kN/m^3

    @model_validator(mode="after")
    def _check_water(self):
        if self.water_height_front > self.water_height:
            raise ValueError("water_height_front must be <= water_height")
        return self


# ---------------------------------------------------------------------------
# Check result bundle
# ---------------------------------------------------------------------------

@dataclass
class WallActionResult:
    """All actions reduced to the base-slab toe (per metre run)."""

    V_d: float       # Total vertical force [kN/m] (positive down)
    H_d: float       # Total horizontal force [kN/m] (positive towards the toe)
    M_dst: float     # Destabilising moment about toe [kN·m/m]
    M_stb: float     # Stabilising moment about toe [kN·m/m]
    x_R: float       # Distance from toe to the resultant on the base plane [m]
    e_x: float       # Eccentricity from base centroid [m]
    qty_components: List[Tuple[str, float, float, float]] = field(default_factory=list)
    # (label, F_v, F_h, lever_arm_about_toe)

    @property
    def M_net(self) -> float:
        return self.M_stb - self.M_dst

    @property
    def overturning_FoS(self) -> float:
        return self.M_stb / self.M_dst if self.M_dst > 0 else float("inf")


@dataclass
class RetainingWallCheck:
    """Full ULS check bundle for one (DA, loading) configuration."""

    design_approach: str
    actions: WallActionResult

    # Bearing
    bearing_q_Ed: float
    bearing_q_Rd: float
    bearing_utilization: float

    # Sliding
    sliding_H_Ed: float
    sliding_H_Rd: float
    sliding_utilization: float
    include_passive: bool

    # Overturning
    overturning_utilization: float
    middle_third: bool

    # Structural critical-section forces (per metre run)
    M_stem_base: float
    V_stem_base: float
    M_heel: float
    V_heel: float
    M_toe: float
    V_toe: float

    # Case governing bearing (`actions` is the one governing sliding)
    bearing_actions: Optional[WallActionResult] = None
    gamma_Rv: float = 1.0
    annex: str = ""
    avisos: List[str] = field(default_factory=list)

    @property
    def estado(self) -> str:
        """Never «CUMPLE»: reinforcement, overall stability and settlement are not
        checked here. `foundationcalc.muros.comprobar_muro` does the full check."""
        return "INCOMPLETO" if self.all_ok else "NO CUMPLE"

    @property
    def all_ok(self) -> bool:
        """Only bearing, sliding and overturning; see `estado`."""
        return (
            self.bearing_utilization <= 1.0
            and self.sliding_utilization <= 1.0
            and self.overturning_utilization <= 1.0
        )


# ---------------------------------------------------------------------------
# Solver
# ---------------------------------------------------------------------------

class CantileverWallDesigner:
    """Compose geometry + loads + DA factors and run all checks."""

    def __init__(
        self,
        geometry: CantileverWallGeometry,
        loading: RetainingWallLoading,
        concrete: Concrete,
        design_approach: DesignApproach = DesignApproach.DA2,
        bearing_formula: BearingCapacityFormula = BearingCapacityFormula.CHEN_EC7,
        include_passive_in_front: bool = False,
        annex: NationalAnnex = NationalAnnex.SPAIN,
        structure_type: str = "building",
    ):
        """``annex`` is Spain by default (AN/UNE-EN 1997-1: γR;v = 2.15 for
        ``structure_type="building"``, 1.85 for ``"other"``); pass
        ``NationalAnnex.EU_RECOMMENDED`` for the recommended 1.40."""
        if structure_type not in ("building", "other"):
            raise ValueError("structure_type must be 'building' or 'other'")
        self.geo = geometry
        self.load = loading
        self.concrete = concrete
        self.da = design_approach
        self.bearing_formula = bearing_formula
        self.include_passive = include_passive_in_front
        self.annex = annex
        self.structure_type = structure_type

    def _pf(self, limit_state: LimitState):
        return get_partial_factors(self.da, limit_state, self.annex, self.structure_type)

    # ---------------------------------------------------------- self-weights
    def _self_weight_components(self) -> List[Tuple[str, float, float]]:
        """List of (label, weight_kN_per_m, lever_arm_about_toe_m) for stabilising loads."""
        g = self.geo
        gc = self.concrete.unit_weight
        gamma_soil = self.load.backfill.unit_weight

        items: List[Tuple[str, float, float]] = []
        # 1. Base slab — rectangular, centroid at B/2
        W_base = g.B * g.base_thickness * gc
        items.append(("base", W_base, g.B / 2.0))
        # 2. Stem: trapezium with a vertical back face, like the backfill below
        avg_stem = 0.5 * (g.stem_top + g.stem_bottom)
        W_stem = avg_stem * g.H * gc
        a, b = g.stem_top, g.stem_bottom
        x_stem = g.toe + b - (a * a + a * b + b * b) / (3.0 * (a + b))
        items.append(("stem", W_stem, x_stem))
        # 3. Backfill over the heel
        #    (saturated below the water level; water inside it weighs too, the
        #    uplift on the base underside is a separate action)
        W_fill = g.heel * self._backfill_vertical_stress()
        x_fill = g.toe + g.stem_bottom + g.heel / 2.0
        items.append(("backfill_heel", W_fill, x_fill))
        #    Wedge between the horizontal through the stem top and the slope
        rise = g.heel * math.tan(math.radians(self.load.backfill_slope_deg))
        if rise != 0.0:
            items.append(("backfill_slope", 0.5 * g.heel * rise * gamma_soil,
                          g.toe + g.stem_bottom + 2.0 * g.heel / 3.0))
        # 4. Surcharge above the heel (variable load)
        if self.load.surcharge_q > 0:
            W_surcharge = g.heel * self.load.surcharge_q
            items.append(("surcharge_heel", W_surcharge, x_fill))
        # 5. Soil over the toe (if any embedment)
        if g.embedment_front > 0:
            W_toe_soil = g.toe * g.embedment_front * self._front_gamma
            items.append(("soil_toe", W_toe_soil, g.toe / 2.0))
        return items

    @property
    def _front_gamma(self) -> float:
        """Unit weight of the soil over the toe: the ground in front, not the backfill, when it is given."""
        return self.load.front_unit_weight or self.load.backfill.unit_weight

    def _backfill_vertical_stress(self) -> float:
        """Total vertical stress of the backfill on top of the heel, kPa."""
        soil, H = self.load.backfill, self.geo.H
        wet = min(max(self.load.water_height - self.geo.base_thickness, 0.0), H)
        return soil.unit_weight * (H - wet) + (soil.saturated_unit_weight or soil.unit_weight) * wet

    # ----------------------------------------------------- earth-pressure
    def _virtual_back_height(self) -> float:
        """Height of the plane that receives the thrust, from the base underside.

        On the virtual back the ground surface has already risen heel·tan α.
        """
        g = self.geo
        rise = 0.0
        if self.load.analysis_method == "rankine_virtual_back":
            rise = g.heel * math.tan(math.radians(self.load.backfill_slope_deg))
        return g.H + g.base_thickness + rise

    def _phi_d(self, gamma_phi: float) -> float:
        """Design friction angle: tan φ_d = tan φ_k/γ_φ (EN 1997-1 §2.4.6.2), degrees."""
        return math.degrees(math.atan(math.tan(math.radians(self.load.backfill.friction_angle)) / gamma_phi))

    # Least earth pressure, as a fraction of the effective vertical stress
    min_pressure_ratio: float = 0.0

    def _earth_resultant(self, K: float, height: float, water: float, c: float = 0.0) -> Tuple[float, float]:
        """(P, M about the foot) of K·σ'v − 2c√K over ``height`` with water up to ``water``.

        Tension is not transmitted: above the depth of the tension crack the pressure is zero.

        Below the water level γ' = γ_sat − γ_w; if γ_sat is unknown the full γ
        is kept, which overestimates the thrust.
        """
        soil = self.load.backfill
        hw = min(water, height)
        dry = height - hw
        g_sub = soil.effective_unit_weight(below_water=True, gamma_w=self.load.gamma_w)
        k_min = self.min_pressure_ratio
        if c > 0:
            # max(K·σ' − 2c√K, k_min·σ') = k_min·σ' + max((K − k_min)·σ' − 2c√K, 0)
            less = 2.0 * c * math.sqrt(max(K, 1e-12))
            P, M = self._earth_resultant(0.0, height, water)
            sv, foot, K = 0.0, height, max(K - k_min, 0.0)   # σ'v at the top of the segment; its height above the foot
            for g, h in ((soil.unit_weight, dry), (g_sub, hw)):
                p0, p1 = K * sv - less, K * (sv + g * h) - less
                sv, foot = sv + g * h, foot - h
                if p1 <= 0:
                    continue
                y = h if p0 >= 0 else h * p1 / (p1 - p0)   # loaded height
                p0 = max(p0, 0.0)
                P += (p0 + p1) / 2 * y
                M += (p0 + p1) / 2 * y * foot + p0 * y ** 2 / 2 + (p1 - p0) * y ** 2 / 6
            return P, M
        K = max(K, k_min)
        top = K * soil.unit_weight * dry                 # σ'h at the water level
        P1, P2, P3 = 0.5 * top * dry, top * hw, 0.5 * K * g_sub * hw ** 2
        return P1 + P2 + P3, P1 * (hw + dry / 3.0) + P2 * hw / 2.0 + P3 * hw / 3.0

    def _active_thrust_parts(self, gamma_phi: float = 1.0, gamma_c: float = 1.0) -> dict:
        """Characteristic active thrust split into earth (γ_G) and surcharge (γ_Q) parts.

        - **Rankine on the virtual back**: `Ka_rankine_inclined`, thrust
          parallel to the slope; its vertical part acts at the heel end.
        - **Coulomb on the actual stem back**: thrust inclined δ. With a heel
          the friction on the stem is internal to the block wall + soil over
          the heel, whose full weight is already counted, so the vertical part
          is only added when there is no heel.
        """
        H_v = self._virtual_back_height()
        phi = self._phi_d(gamma_phi)
        alpha = self.load.backfill_slope_deg
        c = self.load.backfill.cohesion / gamma_c
        if self.load.analysis_method == "rankine_virtual_back":
            K = Ka_rankine_inclined(phi, alpha)
            incl = math.radians(alpha)          # thrust parallel to the slope
            vertical = 1.0
        else:
            delta = phi * self.load.delta_over_phi
            K = Ka_coulomb(phi, delta, 90.0, alpha)
            incl = math.radians(delta)          # δ_w from the back-face normal
            vertical = 1.0 if self.geo.heel == 0 else 0.0

        P_earth, M_earth = self._earth_resultant(K, H_v, self.load.water_height, c)
        P_surch = K * self.load.surcharge_q * H_v
        return {
            "K": K,
            "P_h_earth": P_earth * math.cos(incl),
            "P_v_earth": vertical * P_earth * math.sin(incl),
            "z_earth": M_earth / P_earth if P_earth > 0 else 0.0,
            "P_h_surch": P_surch * math.cos(incl),
            "P_v_surch": vertical * P_surch * math.sin(incl),
            "z_surch": H_v / 2.0,
        }

    def _active_thrust(self) -> Tuple[float, float, float]:
        """(P_h, P_v, lever_arm_above_base_for_P_h), characteristic totals."""
        p = self._active_thrust_parts()
        P_h = p["P_h_earth"] + p["P_h_surch"]
        P_v = p["P_v_earth"] + p["P_v_surch"]
        M = p["P_h_earth"] * p["z_earth"] + p["P_h_surch"] * p["z_surch"]
        z = M / P_h if P_h > 0 else 0.0
        return P_h, P_v, z

    def _water_thrust(self) -> Tuple[float, float]:
        """Net horizontal water thrust (back minus front) and its lever arm above the base."""
        hb, hf = self.load.water_height, self.load.water_height_front
        P = 0.5 * self.load.gamma_w * (hb ** 2 - hf ** 2)
        if P <= 0:
            return 0.0, 0.0
        return P, self.load.gamma_w * (hb ** 3 - hf ** 3) / 6.0 / P

    def _uplift_pressure(self, x: float) -> float:
        """Water pressure under the base, linear from the front level to the back level, kPa."""
        hb, hf = self.load.water_height, self.load.water_height_front
        return self.load.gamma_w * (hf + (hb - hf) * x / self.geo.B)

    def _uplift(self) -> Tuple[float, float]:
        """(U, lever arm about the toe) of the uplift on the base underside."""
        B, u0, u1 = self.geo.B, self._uplift_pressure(0.0), self._uplift_pressure(self.geo.B)
        U = 0.5 * (u0 + u1) * B
        return U, (B ** 2 * (u0 + 2.0 * u1) / 6.0 / U if U > 0 else 0.0)

    def _foundation_gamma(self) -> float:
        """Unit weight in the N_γ term: submerged with water at or above the base,
        interpolated over a depth B when the water table is below it."""
        soil, zw = self.load.foundation_soil, self.load.water_depth_below_base
        sub = (soil.saturated_unit_weight or soil.unit_weight) - self.load.gamma_w
        if self.load.water_height > 0:
            return sub
        if zw is None or zw >= self.geo.B:
            return soil.unit_weight
        return sub + (soil.unit_weight - sub) * zw / self.geo.B

    def _passive_thrust_front(self) -> Tuple[float, float]:
        """Passive resistance in front of the base (optional).

        EN 1997-1 §9.3.2.2: the ground in front is lowered 10 % of the retained
        height, up to 0.5 m.
        """
        g = self.geo
        D = g.embedment_front + g.base_thickness
        h = D - min(0.1 * max(g.H_total - D, 0.0), 0.5)
        if not self.include_passive or h <= 0:
            return 0.0, 0.0
        soil = self.load.foundation_soil
        gamma = soil.unit_weight if self.load.water_height <= 0 else self._foundation_gamma()
        res = passive_thrust(H=h, gamma=gamma, phi_deg=soil.friction_angle, c_prime=soil.cohesion)
        return res.thrust_P, res.point_of_application_z

    # -------------------------------------------------- factored ULS actions
    def _factored_actions(
        self,
        weight_factor: Optional[float] = None,
        uplift_factor: Optional[float] = None,
        surcharge_on_heel: bool = False,
        factors: Optional[Tuple[float, float]] = None,
    ) -> WallActionResult:
        """Design actions at the base for one load case.

        Default case: minimum vertical load (weights × γ_G,fav, uplift ×
        γ_G,unfav, surcharge only behind the heel). ``factors`` = (γ_G, γ_Q)
        replaces the ULS factors, weights included, with φ'_k.
        """
        act = self._pf(LimitState.GEO).actions
        soil = self._pf(LimitState.GEO).soil
        gG, gQ = factors or (act.gamma_G_unfav, act.gamma_Q_unfav)
        wf = gG if factors else act.gamma_G_fav if weight_factor is None else weight_factor
        uf = gG if uplift_factor is None else uplift_factor

        V = M_stb = M_dst = H = 0.0
        components: List[Tuple[str, float, float, float]] = []

        def add(name: str, Fv: float, Fh: float, lever: float) -> None:
            nonlocal V, H, M_stb, M_dst
            V += Fv
            H += Fh
            if Fh != 0.0:
                M_dst += Fh * lever
            elif Fv >= 0.0:
                M_stb += Fv * lever
            else:
                M_dst -= Fv * lever
            components.append((name, Fv, Fh, lever))

        for name, W, lever in self._self_weight_components():
            if name == "surcharge_heel":
                if surcharge_on_heel:
                    add(name, gQ * W, 0.0, lever)
            else:
                add(name, wf * W, 0.0, lever)

        tp = self._active_thrust_parts() if factors else self._active_thrust_parts(soil.gamma_phi, soil.gamma_c)
        add("active_Pv", gG * tp["P_v_earth"] + gQ * tp["P_v_surch"], 0.0, self.geo.x_back_of_heel)
        P_h = gG * tp["P_h_earth"] + gQ * tp["P_h_surch"]
        M_h = gG * tp["P_h_earth"] * tp["z_earth"] + gQ * tp["P_h_surch"] * tp["z_surch"]
        add("active_Ph", 0.0, P_h, M_h / P_h if P_h > 0 else 0.0)
        P_w, z_w = self._water_thrust()
        if P_w > 0:
            add("water", 0.0, gG * P_w, z_w)
        U, x_u = self._uplift()
        if U > 0 and uf > 0:
            add("uplift", -uf * U, 0.0, x_u)

        x_R = (M_stb - M_dst) / V if V > 0 else 0.0
        return WallActionResult(V_d=V, H_d=H, M_dst=M_dst, M_stb=M_stb, x_R=x_R,
                                e_x=self.geo.B / 2.0 - x_R, qty_components=components)

    def _cases(self) -> List[Tuple[float, float, bool]]:
        """(weight factor, uplift factor, surcharge on the heel) of every load case."""
        a = self._pf(LimitState.GEO).actions
        factors = sorted({a.gamma_G_fav, a.gamma_G_unfav})
        uplift = factors if self.load.water_height > 0 else [a.gamma_G_unfav]
        q = (False, True) if self.load.surcharge_q > 0 else (False,)
        return list(product(factors, uplift, q))

    # ------------------------------------------------ structural critical sections
    def _stem_forces(self, factors: Optional[Tuple[float, float]] = None) -> Tuple[float, float]:
        """(M, V) at the stem base: earth, surcharge and water on the stem height H.

        ``factors`` = (γ_G, γ_Q) replaces the ULS factors, with φ'_k (used for
        serviceability). The favourable effect of cohesion is left out.
        """
        pf = self._pf(LimitState.STR)
        gG, gQ = factors or (pf.actions.gamma_G_unfav, pf.actions.gamma_Q_unfav)
        phi = self._phi_d(1.0 if factors else pf.soil.gamma_phi)
        alpha, H = self.load.backfill_slope_deg, self.geo.H
        if self.load.use_coulomb:
            K = Ka_coulomb(phi, phi * self.load.delta_over_phi, 90.0, alpha)
        else:
            K = Ka_rankine_inclined(phi, alpha)
        hw = min(max(self.load.water_height - self.geo.base_thickness, 0.0), H)
        P, M = self._earth_resultant(K, H, hw)
        q, gw = K * self.load.surcharge_q, self.load.gamma_w
        return (gG * (M + gw * hw ** 3 / 6.0) + gQ * q * H ** 2 / 2.0,
                gG * (P + gw * hw ** 2 / 2.0) + gQ * q * H)

    def _contact_pressure(self, a: WallActionResult, x: float) -> float:
        """Effective ground pressure under the base at x from the toe, no tension, kPa.

        Linear inside the core; triangular over a' = 3·(B/2 − |e|) outside it.
        """
        V, B, e = a.V_d, self.geo.B, a.e_x
        if abs(e) <= B / 6.0 + 1e-12:
            return V / B * (1.0 + 12.0 * e * (B / 2.0 - x) / B ** 2)
        a_prime = max(3.0 * (B / 2.0 - abs(e)), 1e-6)
        dist = x if e > 0 else (B - x)
        return max(2.0 * V / a_prime * (1.0 - dist / a_prime), 0.0)

    def _slab_section(self, a: WallActionResult, wf: float, uf: float, q_heel: bool, side: str,
                      offset: float = 0.0, gQ: Optional[float] = None) -> Tuple[float, float]:
        """Signed (M, V) at ``offset`` from the stem face, loads and reaction of the same case.

        ``side="heel"``: positive with tension on top. ``side="toe"``: positive
        with tension at the bottom.
        """
        g = self.geo
        if gQ is None:
            gQ = self._pf(LimitState.GEO).actions.gamma_Q_unfav
        heel = side == "heel"
        length = (g.heel if heel else g.toe) - offset
        if length <= 0:
            return 0.0, 0.0
        w_slab = self.concrete.unit_weight * g.base_thickness
        if heel:
            w0 = wf * (w_slab + self._backfill_vertical_stress()) + (gQ * self.load.surcharge_q if q_heel else 0.0)
            slope = wf * self.load.backfill.unit_weight * math.tan(math.radians(self.load.backfill_slope_deg))
            # Vertical part of the thrust on the virtual back: hangs from the heel end
            V = next(c[1] for c in a.qty_components if c[0] == "active_Pv")
            M = V * length
        else:
            w0, slope = wf * (w_slab + self._front_gamma * g.embedment_front), 0.0
            V = M = 0.0
        n = 400
        ds = length / n
        for i in range(n):
            s = offset + (i + 0.5) * ds                      # from the stem face outwards
            x = g.toe + g.stem_bottom + s if heel else g.toe - s
            f = (w0 + slope * s - self._contact_pressure(a, x) - uf * self._uplift_pressure(x)) * ds
            V += f
            M += f * (s - offset)
        return (M, V) if heel else (-M, -V)

    def _slab_forces(self, actions: WallActionResult, wf: float, uf: float, q_heel: bool) -> dict:
        """|M|, |V| of heel and toe at the stem faces for one case."""
        Mh, Vh = self._slab_section(actions, wf, uf, q_heel, "heel")
        Mt, Vt = self._slab_section(actions, wf, uf, q_heel, "toe")
        return {"M_heel": abs(Mh), "V_heel": abs(Vh), "M_toe": abs(Mt), "V_toe": abs(Vt)}

    # --------------------------------------------------------------- checks
    def _bearing_star(self, uplift: float, q_heel: bool) -> Tuple[Tuple[float, float, float], WallActionResult]:
        """DA-2*: B' and load inclination from characteristic actions, factors on the effects."""
        k = self._factored_actions(uplift_factor=uplift, surcharge_on_heel=q_heel, factors=(1.0, 1.0))
        act = self._pf(LimitState.GEO).actions
        d = self._factored_actions(act.gamma_G_unfav, uplift, q_heel)
        _, q_Rd, _ = self._bearing(k)
        B_eff = self.geo.B - 2.0 * abs(k.e_x)
        if q_Rd <= 0:
            return (math.inf, 0.0, math.inf), k
        q_Ed = d.V_d / B_eff
        return (q_Ed, q_Rd, q_Ed / q_Rd), k

    # (ξ in degrees, q in kPa) when the ground descends in front of the toe
    front_slope: Optional[Tuple[float, float]] = None

    def _bearing(self, a: WallActionResult) -> Tuple[float, float, float]:
        """(q_Ed, q_Rd, utilization) of one case, EN 1997-1 Annex D for a strip."""
        g, pf, soil = self.geo, self._pf(LimitState.GEO), self.load.foundation_soil
        B_eff = g.B - 2.0 * abs(a.e_x)
        if a.V_d <= 0 or B_eff <= 0:
            return math.inf, 0.0, math.inf          # resultant outside the base
        # L = 1 km: shape factors of an infinitely long wall. With the 10 m used
        # before, s_q reached 1.2 and the resistance was overestimated.
        L = 1000.0
        strip = RectangularFoundation(length=L * 1000.0, width=g.B * 1000.0,
                                      thickness=g.base_thickness * 1000.0,
                                      embedment_depth=(g.embedment_front + g.base_thickness) * 1000.0)
        overburden = (self.load.front_unit_weight or soil.unit_weight) * (g.embedment_front + g.base_thickness)
        xi, q_slope = self.front_slope or (0.0, 0.0)
        kw = dict(foundation=strip, e_x=0.0, e_y=abs(a.e_x), H_load=a.H_d * L,
                  gamma_Rv=pf.resistance.gamma_Rv)
        if self.load.drained_design:
            wedge = soil.model_copy(update={"unit_weight": self._foundation_gamma()})
            bc = drained_bearing_capacity(
                soil=wedge, V_load=a.V_d * L,
                overburden_pressure=max(overburden - self._uplift_pressure(0.0), 0.0) if self.front_slope is None else q_slope,
                g_factors=design_slope_factors(xi, soil.friction_angle),
                gamma_phi=pf.soil.gamma_phi, gamma_c=pf.soil.gamma_c,
                gamma_gamma=pf.soil.gamma_gamma, formula=self.bearing_formula, **kw)
        else:
            bc = undrained_bearing_capacity(soil=soil, slope_deg=xi,
                                            overburden_pressure=overburden if self.front_slope is None else q_slope,
                                            gamma_cu=pf.soil.gamma_cu, **kw)
        q_Ed, q_Rd = a.V_d / B_eff, bc.q_ult / pf.resistance.gamma_Rv
        return q_Ed, q_Rd, q_Ed / max(q_Rd, 1e-6)

    def _sliding(self, a: WallActionResult) -> Tuple[float, float]:
        """(H_Rd, utilization) of one case, EN 1997-1 §6.5.3 on the effective width."""
        pf, soil = self._pf(LimitState.GEO), self.load.foundation_soil
        B_eff = max(self.geo.B - 2.0 * abs(a.e_x), 0.0)
        V = max(a.V_d, 0.0)
        if self.load.drained_design:
            R = (V * math.tan(math.radians(soil.friction_angle)) / pf.soil.gamma_phi
                 + B_eff * soil.cohesion / pf.soil.gamma_c) / pf.resistance.gamma_Rh
        else:
            if soil.undrained_shear_strength is None:
                raise ValueError("Undrained design needs `undrained_shear_strength` (c_u).")
            R = min(B_eff * soil.undrained_shear_strength / pf.soil.gamma_cu / pf.resistance.gamma_Rh,
                    0.4 * V)
        if self.include_passive:
            R += self._passive_thrust_front()[0] / pf.resistance.gamma_Re
        return R, a.H_d / max(R, 1e-6)

    def _overturning(self) -> float:
        """EQU about the toe, from characteristic values (Table A.1 and γ_M of A.2).

        Heel surcharge is favourable and left out; uplift is destabilising.
        """
        pf = self._pf(LimitState.EQU)
        gG_dst, gG_stb = pf.actions.gamma_G_unfav, pf.actions.gamma_G_fav
        tp = self._active_thrust_parts(pf.soil.gamma_phi, pf.soil.gamma_c)
        P_w, z_w = self._water_thrust()
        U, x_u = self._uplift()
        M_dst = (gG_dst * (tp["P_h_earth"] * tp["z_earth"] + P_w * z_w + U * x_u)
                 + pf.actions.gamma_Q_unfav * tp["P_h_surch"] * tp["z_surch"])
        M_stb = gG_stb * (
            sum(W * x for name, W, x in self._self_weight_components() if name != "surcharge_heel")
            + tp["P_v_earth"] * self.geo.x_back_of_heel)
        return M_dst / max(M_stb, 1e-6)

    def _avisos(self) -> List[str]:
        g, q = self.geo, self.load
        out = ["No se comprueban estabilidad global, asientos, armado ni sismo."]
        if g.key_depth > 0:
            out.append("El tacón bajo la zapata no se tiene en cuenta.")
        if self.annex == NationalAnnex.SPAIN and self.da not in (DesignApproach.DA2, DesignApproach.DA2_STAR):
            out.append("El Anejo Nacional español prescribe DA-2 para este estado límite.")
        if self.da == DesignApproach.DA2:
            out.append("DA-2 con coeficientes en las acciones: la excentricidad y la inclinación se calculan con el "
                       "empuje mayorado. DA-2* (en los efectos) da menos aprovechamiento en hundimiento; el Anejo "
                       "español no dice cuál usar.")
        need = g.H * math.tan(math.radians(45.0 - q.backfill.friction_angle / 2.0))
        if q.analysis_method == "rankine_virtual_back" and g.heel < need:
            out.append(f"Talón de {g.heel:.2f} m, menor que H·tan(45 − φ/2) = {need:.2f} m: la cuña de Rankine "
                       "corta el alzado y el trasdós virtual es aproximado.")
        if q.water_height > 0:
            out.append("Subpresión lineal bajo la base entre los dos niveles de agua; no se comprueba sifonamiento.")
            if q.backfill.saturated_unit_weight is None:
                out.append("Sin peso específico saturado del relleno: el empuje usa el peso total bajo el agua "
                           "(del lado de la seguridad).")
        return out

    # --------------------------------------------------------------- run
    def check(self) -> RetainingWallCheck:
        pf = self._pf(LimitState.GEO)
        worst_b = worst_s = None
        slab = {"M_heel": 0.0, "V_heel": 0.0, "M_toe": 0.0, "V_toe": 0.0}
        middle_third = True
        for case in self._cases():
            a = self._factored_actions(*case)
            # Undrained bearing works in total stresses: no uplift deducted
            ab = a if self.load.drained_design else self._factored_actions(case[0], 0.0, case[2])
            if self.da == DesignApproach.DA2_STAR:
                b, ab = self._bearing_star(1.0 if self.load.drained_design else 0.0, case[2])
            else:
                b = self._bearing(ab)
            sl = self._sliding(a)
            if worst_b is None or b[2] > worst_b[0][2]:
                worst_b = (b, ab)
            if worst_s is None or sl[1] > worst_s[0][1]:
                worst_s = (sl, a)
            middle_third = middle_third and abs(a.e_x) <= self.geo.B / 6.0
            for k, v in self._slab_forces(a, *case).items():
                slab[k] = max(slab[k], v)
        (q_Ed, q_Rd, u_b), act_b = worst_b
        (H_Rd, u_s), act_s = worst_s
        M_stem, V_stem = self._stem_forces()
        return RetainingWallCheck(
            design_approach=self.da.value,
            actions=act_s,
            bearing_q_Ed=q_Ed, bearing_q_Rd=q_Rd, bearing_utilization=u_b,
            sliding_H_Ed=act_s.H_d, sliding_H_Rd=H_Rd, sliding_utilization=u_s,
            include_passive=self.include_passive,
            overturning_utilization=self._overturning(),
            middle_third=middle_third,
            M_stem_base=M_stem, V_stem_base=V_stem, **slab,
            bearing_actions=act_b, gamma_Rv=pf.resistance.gamma_Rv, annex=self.annex.value,
            avisos=self._avisos(),
        )


__all__ = [
    "CantileverWallGeometry",
    "RetainingWallLoading",
    "WallActionResult",
    "RetainingWallCheck",
    "CantileverWallDesigner",
]
