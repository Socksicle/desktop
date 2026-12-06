"""HCT (CAM16 hue/chroma + CIELAB L*) conversion.

Material 3 tonal palettes are defined in HCT: hue and chroma from CAM16,
tone from CIELAB L*. Keeping all three axes in those units is what makes
the M3 recipe constants (chroma 36, tone 80, hue rotations) apply as
designed. See material_color_utilities/hct for the reference algorithm.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

_WHITE_POINT_D65 = (95.047, 100.0, 108.883)

# M3 sRGB matrices, scaled so Y is 0..100.
_XYZ_FROM_LINRGB = (
    (0.41233895, 0.35762064, 0.18051042),
    (0.2126, 0.7152, 0.0722),
    (0.01932141, 0.11916382, 0.95034478),
)
_LINRGB_FROM_XYZ = (
    (3.2413774792388685, -1.5376652402851851, -0.49885366846268053),
    (-0.9691452513005321, 1.8758853451067872, 0.04156585616912061),
    (0.05562093689691305, -0.20395524564742123, 1.0571799111220335),
)
_CAM16RGB_FROM_XYZ = (
    (0.401288, 0.650173, -0.051461),
    (-0.250268, 1.204414, 0.045854),
    (-0.002079, 0.048952, 0.953127),
)
_XYZ_FROM_CAM16RGB = (
    (1.86206786, -1.01125463, 0.14918677),
    (0.38752654, 0.62144744, -0.00897398),
    (-0.01584150, -0.03412294, 1.04996444),
)

_LAB_E = 216.0 / 24389.0
_LAB_KAPPA = 24389.0 / 27.0


def _matmul(matrix, vector: tuple[float, float, float]) -> tuple[float, float, float]:
    return tuple(sum(coefficient * value for coefficient, value in zip(row, vector)) for row in matrix)


def _y_from_lstar(lstar: float) -> float:
    ft = (lstar + 16.0) / 116.0
    ft3 = ft ** 3
    return 100.0 * (ft3 if ft3 > _LAB_E else (116.0 * ft - 16.0) / _LAB_KAPPA)


def _lstar_from_y(y: float) -> float:
    t = y / 100.0
    ft = t ** (1.0 / 3.0) if t > _LAB_E else (_LAB_KAPPA * t + 16.0) / 116.0
    return 116.0 * ft - 16.0


def _linearize(channel: int) -> float:
    v = channel / 255.0
    if v <= 0.040449936:
        return v / 12.92 * 100.0
    return ((v + 0.055) / 1.055) ** 2.4 * 100.0


def _delinearize(component: float) -> int:
    v = component / 100.0
    if v <= 0.0031308:
        srgb = v * 12.92
    else:
        srgb = 1.055 * v ** (1.0 / 2.4) - 0.055
    return max(0, min(255, round(srgb * 255.0)))


@dataclass(frozen=True)
class _ViewingConditions:
    n: float
    aw: float
    nbb: float
    ncb: float
    c: float
    nc: float
    rgb_d: tuple[float, float, float]
    fl: float
    fl_root: float
    z: float


def _default_viewing_conditions() -> _ViewingConditions:
    r_w, g_w, b_w = _matmul(_CAM16RGB_FROM_XYZ, _WHITE_POINT_D65)

    surround = 2.0
    f = 0.8 + surround / 10.0
    c = 0.59 + (0.69 - 0.59) * (f - 0.9) * 10.0
    adapting_luminance = (200.0 / math.pi) * _y_from_lstar(50.0) / 100.0
    d = f * (1.0 - (1.0 / 3.6) * math.exp((-adapting_luminance - 42.0) / 92.0))
    d = min(1.0, max(0.0, d))
    rgb_d = (
        d * (100.0 / r_w) + 1.0 - d,
        d * (100.0 / g_w) + 1.0 - d,
        d * (100.0 / b_w) + 1.0 - d,
    )

    k = 1.0 / (5.0 * adapting_luminance + 1.0)
    k4 = k ** 4
    k4f = 1.0 - k4
    fl = k4 * adapting_luminance + 0.1 * k4f * k4f * ((5.0 * adapting_luminance) ** (1.0 / 3.0))

    n = _y_from_lstar(50.0) / _WHITE_POINT_D65[1]
    z = 1.48 + math.sqrt(n)
    nbb = 0.725 / n ** 0.2

    adapted = []
    for factor, rgb_d_channel in zip((r_w, g_w, b_w), rgb_d):
        af = (fl * rgb_d_channel * factor / 100.0) ** 0.42
        adapted.append(400.0 * af / (af + 27.13))
    aw = (2.0 * adapted[0] + adapted[1] + 0.05 * adapted[2]) * nbb

    return _ViewingConditions(
        n=n,
        aw=aw,
        nbb=nbb,
        ncb=nbb,
        c=c,
        nc=f,
        rgb_d=rgb_d,
        fl=fl,
        fl_root=fl ** 0.25,
        z=z,
    )


_VC = _default_viewing_conditions()


def rgb_to_hct(red: int, green: int, blue: int) -> tuple[float, float, float]:
    """sRGB bytes -> (CAM16 hue, CAM16 chroma, CIELAB L* tone)."""
    if red == green == blue:
        return 0.0, 0.0, _lstar_from_y(_linearize(red))
    linear_rgb = (_linearize(red), _linearize(green), _linearize(blue))
    x, y, z = _matmul(_XYZ_FROM_LINRGB, linear_rgb)
    r_c, g_c, b_c = _matmul(_CAM16RGB_FROM_XYZ, (x, y, z))

    responses = []
    for i, cone in enumerate((r_c, g_c, b_c)):
        adapted = _VC.rgb_d[i] * cone
        af = (_VC.fl * abs(adapted) / 100.0) ** 0.42
        responses.append(math.copysign(400.0 * af / (af + 27.13), adapted))
    r_a, g_a, b_a = responses

    a = (11.0 * r_a - 12.0 * g_a + b_a) / 11.0
    b_axis = (r_a + g_a - 2.0 * b_a) / 9.0
    u = (20.0 * r_a + 20.0 * g_a + 21.0 * b_a) / 20.0
    p2 = (40.0 * r_a + 20.0 * g_a + b_a) / 20.0

    hue = math.degrees(math.atan2(b_axis, a)) % 360.0
    hue_prime = hue + 360.0 if hue < 20.14 else hue
    e_hue = 0.25 * (math.cos(math.radians(hue_prime) + 2.0) + 3.8)
    p1 = (50000.0 / 13.0) * e_hue * _VC.nc * _VC.ncb
    t = p1 * math.hypot(a, b_axis) / (u + 0.305)
    alpha = t ** 0.9 * (1.64 - 0.29 ** _VC.n) ** 0.73

    j = 100.0 * ((p2 * _VC.nbb) / _VC.aw) ** (_VC.c * _VC.z)
    chroma = alpha * math.sqrt(max(0.0, j) / 100.0)
    return hue, chroma, _lstar_from_y(y)


def _xyz_from_jch(j: float, chroma: float, hue: float) -> tuple[float, float, float] | None:
    alpha = 0.0 if chroma == 0.0 or j == 0.0 else chroma / math.sqrt(j / 100.0)
    t = (alpha / (1.64 - 0.29 ** _VC.n) ** 0.73) ** (1.0 / 0.9)

    h_rad = math.radians(hue)
    e_hue = 0.25 * (math.cos(h_rad + 2.0) + 3.8)
    ac = _VC.aw * (j / 100.0) ** (1.0 / _VC.c / _VC.z)
    p1 = e_hue * (50000.0 / 13.0) * _VC.nc * _VC.ncb
    p2 = ac / _VC.nbb

    h_sin = math.sin(h_rad)
    h_cos = math.cos(h_rad)
    denominator = 23.0 * p1 + 11.0 * t * h_cos + 108.0 * t * h_sin
    if denominator == 0.0:
        return None
    gamma = 23.0 * (p2 + 0.305) * t / denominator
    a = gamma * h_cos
    b = gamma * h_sin

    responses = (
        (460.0 * p2 + 451.0 * a + 288.0 * b) / 1403.0,
        (460.0 * p2 - 891.0 * a - 261.0 * b) / 1403.0,
        (460.0 * p2 - 220.0 * a - 6300.0 * b) / 1403.0,
    )
    cones = []
    for response, rgb_d in zip(responses, _VC.rgb_d):
        if abs(response) >= 400.0:
            return None
        base = 27.13 * abs(response) / (400.0 - abs(response))
        cone = math.copysign(100.0 / _VC.fl * base ** (1.0 / 0.42), response)
        cones.append(cone / rgb_d)

    return _matmul(_XYZ_FROM_CAM16RGB, tuple(cones))


def hct_to_rgb(hue: float, chroma: float, tone: float) -> tuple[int, int, int] | None:
    """HCT -> sRGB bytes, or None when the requested color is outside sRGB.

    Tone is solved numerically: J is bisected until the resulting Y matches
    the CIELAB L* of ``tone``, keeping CAM16 hue and chroma fixed.
    """
    if tone <= 0.0:
        return (0, 0, 0)
    if tone >= 100.0:
        return (255, 255, 255)
    hue = hue % 360.0
    chroma = max(0.0, chroma)
    target_y = _y_from_lstar(tone)

    top = _xyz_from_jch(100.0, chroma, hue)
    if top is None or top[1] < target_y:
        return None

    lo, hi = 0.0, 100.0
    for _ in range(14):
        mid = (lo + hi) / 2.0
        xyz = _xyz_from_jch(mid, chroma, hue)
        if xyz is None:
            return None
        if xyz[1] < target_y:
            lo = mid
        else:
            hi = mid
    xyz = _xyz_from_jch((lo + hi) / 2.0, chroma, hue)
    if xyz is None or not all(math.isfinite(v) for v in xyz):
        return None

    linear = _matmul(_LINRGB_FROM_XYZ, xyz)
    if min(linear) < -0.01 or max(linear) > 100.01:
        return None
    return tuple(_delinearize(c) for c in linear)


class DislikeAnalyzer:
    """Material Design 3 DislikeAnalyzer.

    Identifies and fixes universally disliked colors (muddy olive/khaki)
    based on color preference research (Palmer & Schloss). Matches the
    reference implementation in material-color-utilities (dislike_analyzer.ts):
    triggers only when HCT hue is 90..111, chroma > 16, and tone < 65.
    Fixes disliked colors by raising tone to 70.0 without reducing chroma.
    """

    @staticmethod
    def is_disliked(hue: float, chroma: float, tone: float) -> bool:
        """Return True if an HCT color matches the disliked dark yellow-green criteria."""
        return (
            90.0 <= round(hue) <= 111.0
            and round(chroma) > 16.0
            and round(tone) < 65.0
        )

    @staticmethod
    def fix_if_disliked(hue: float, chroma: float, tone: float) -> tuple[float, float, float]:
        """Brighten tone to 70.0 if disliked, preserving hue and chroma."""
        if DislikeAnalyzer.is_disliked(hue, chroma, tone):
            return (hue, chroma, 70.0)
        return (hue, chroma, tone)

