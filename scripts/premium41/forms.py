"""Fitted dressing study and authored non-reference characters. Units are fractions of stature."""

import numpy as np

from .fit import bake, rgb, smooth
from .mesh import Character, egg, grid, loft

GOLD = [222, 174, 102]
WHITE = [255] * 3


def lacquer(base):
    u, v = grid(256, 512)
    lines = 5 * np.sin(106 * u + v * 4) + 4 * np.cos(149 * u + v * 9)
    return rgb(base[None, None, :] + lines[:, :, None])


def brocade(base):
    u, v = grid(512, 512)
    gold = (abs(np.sin(u * 10 + np.sin(27 * v))) < 0.08) & (np.cos(v * 42 + np.sin(u * 6)) > 0.35)
    gold |= (abs(v - 0.925) < 0.005) | (abs(v - 0.955) < 0.012)
    fold = 1 + 0.12 * np.cos(u * 23 + v * 5) + 0.08 * np.sin(u * 6)
    return rgb(np.where(gold[:, :, None], GOLD, np.array(base) * fold[:, :, None]))


def studio_brocade(base, collar=False):
    """Use graded embroidery edges and restrained, periodic weave below the torso."""
    u, v = grid(512, 512)
    weave = 1 + 0.034 * np.cos(8 * u + 3 * v) + 0.015 * np.sin(37 * u + 43 * v)
    weave += 0.009 * np.cos(52 * u - 128 * v)
    flow = v + 0.010 * np.sin(6 * u) + 0.004 * np.cos(13 * u + 3 * v)
    band = (
        0.72 * smooth((0.006 - abs(flow - 0.906)) / 0.004)
        + 0.92 * smooth((0.008 - abs(flow - 0.953)) / 0.005)
        + 0.58 * smooth((0.004 - abs(flow - 0.97)) / 0.003)
    )
    petals = abs(flow - (0.86 + 0.027 * np.cos(9 * u) + 0.012 * np.cos(18 * u)))
    motif = 0.72 * smooth((0.006 - petals) / 0.004)
    vine = (
        0.19
        * smooth((abs(np.cos(11 * u + v * 5)) - 0.86) / 0.12)
        * smooth((v - 0.29) / 0.20)
        * smooth((0.83 - v) / 0.2)
    )
    piping = 0.57 * smooth((0.006 - abs(flow - 0.046)) / 0.005) if collar else 0
    alpha = np.clip(band + motif + vine + piping, 0, 1)[:, :, None]
    cloth = weave[:, :, None] * np.asarray(base)
    thread = (
        np.array([213, 168, 99])[None, None, :] * (1 + 0.045 * np.cos(31 * u + 15 * v))[:, :, None]
    )
    return rgb(cloth * (1 - alpha) + thread * alpha)


def studio_strands(base, phase=0):
    u, v = grid(256, 512)
    sweep = u + 0.16 * np.sin(2 * np.pi * v + phase)
    grain = 6 * np.sin(21 * sweep + phase) + 4 * np.cos(49 * sweep - 3 * v)
    sheen = 8 * np.exp(-(((v - 0.42 - 0.08 * np.cos(u)) / 0.20) ** 2))
    return rgb(base[None, None, :] + (grain + sheen)[:, :, None])


def swept_surface(rows, steps, sides):
    """Round the joins between authored rings without moving their control points."""
    from scipy.interpolate import PchipInterpolator

    u, v = grid(steps, sides)
    a = np.array(rows)
    t = rows[0][0] + (rows[-1][0] - rows[0][0]) * v
    x, z, rx, rz = (PchipInterpolator(a[:, 0], col)(t) for col in a.T[1:])
    return np.stack([x + rx * np.sin(u), 1 - t, z + rz * np.cos(u)], axis=2)


def authored_face(x, y, z, front, tone, hair, brow):
    # Analytic pigment on a curved face, including eyelids and a swept hairline.
    u = abs(x) / 0.04
    v = (1 - y - 0.08) / 0.066
    col = np.zeros((*v.shape, 3)) + tone

    def paint(a, c):
        nonlocal col
        a = np.clip(a, 0, 1)[:, :, None]
        col = col * (1 - a) + a * np.array(c)

    def spot(x, y, w, h):
        return np.exp(-(((u - x) / w) ** 2) - ((v - y) / h) ** 2)

    paint(0.38 * spot(0.55, 0.23, 0.33, 0.26), [193, 106, 91])
    paint(0.42 * spot(0.18, 0.12, 0.10, 0.28), [155, 90, 71])
    paint(spot(0.13, 0.265, 0.08, 0.033), [98, 58, 52])
    paint(spot(0, 0.25, 0.13, 0.05), [253, 207, 178])
    a = u - 0.46
    b = v + 0.034 + 0.20 * a
    shape = (a / 0.23) ** 2 + (b / 0.072) ** 2
    paint(0.55 * spot(0.44, -0.12, 0.32, 0.14), [95, 50, 45])
    paint(smooth((1.24 - shape) * 5), [52, 28, 25])
    paint(smooth((0.85 - shape) * 8), [248, 236, 215])
    paint(smooth((0.095 - np.hypot(a, b * 1.55)) * 120) * smooth((1 - shape) * 6), [53, 37, 36])
    paint(0.95 * spot(0.43, -0.055, 0.023, 0.021), WHITE)
    paint(
        smooth((0.052 - abs(v + 0.226 + brow * a - 0.75 * a * a)) * 100)
        * smooth((0.31 - abs(a)) * 24),
        [43, 28, 28],
    )
    paint(0.82 * spot(0, 0.503, 0.29, 0.088), [162, 65, 64])
    paint(spot(0, 0.49, 0.30, 0.017), [83, 38, 40])
    paint(
        smooth((0.13 - front) * 12) + smooth((-v - 0.59 + 0.25 * u + 0.065 * np.sin(10 * u)) * 25),
        hair,
    )
    return col


def torso_binding(waist=0.35):
    """Use the same normalized skin anchors on torso, outer robe and woven trim."""
    return [("Neck", 0.158), ("Chest", 0.22), ("Spine", waist), ("Pelvis", 0.46)]


def human(d, s=None, look="legacy", real_profile=None):
    from .hair_sweep import strand_albedo, sweep_tress
    male = s is None
    better = male and look != "legacy"
    real_female = real_profile == "real-female"
    brocade_for = studio_brocade if better else brocade
    h = d["height"]
    ch = Character(h)
    ch.look = look if male else "legacy"
    width = d["build"]
    arm = d["arm"]
    shoulder_ratio = d.get("shoulder_ratio", 1.0)
    waist_ratio = d.get("waist_ratio", 1.0)
    hip_ratio = d.get("hip_ratio", 1.0)
    hem_ratio = d.get("hem_ratio", 1.0)
    cuff_ratio = d.get("cuff_ratio", 1.0)
    upper_arm = d.get("upper_arm_ratio", 1.0)
    leg_girth = d.get("leg_girth_ratio", 1.0)
    lower_robe = 1 + .35 * max(leg_girth - 1, 0)
    waist_width, hip_width = width * waist_ratio, width * hip_ratio
    tone = d["skin"]
    hair = np.float32(d["hair"])
    cloth = d["silk"]
    top = s.t("shoulder") if s else 0.202
    waist = s.t("waist") if s else 0.35
    hem = s.t("hem") if s else 0.89
    wrist = s.t("sleeve_cuff") if s else 0.506
    reach = s.config["wrist_offset"] / s.scale if s else 0.143
    reach *= width
    shoulder = (s.config["shoulder_offset"] / s.scale if s else 0.102) * width
    reach += shoulder * (shoulder_ratio - 1.0)
    shoulder *= shoulder_ratio
    wrist = top + (wrist - top) * arm
    elbow = (top + wrist) / 2
    chin = s.chin_t if s else 0.148
    joint = ch.bone
    joint("Pelvis", None, (0, 0.54, 0))
    joint("Spine", "Pelvis", (0, 0.65, 0))
    joint("Chest", "Spine", (0, 0.735, 0))
    joint("Neck", "Chest", (0, 0.81, 0))
    joint("Head", "Neck", (0, 1 - chin, -0.004))
    for side, a in (("L", 1), ("R", -1)):
        joint("Arm" + side, "Chest", (a * shoulder, 1 - top, 0))
        joint("Elbow" + side, "Arm" + side, (a * (reach + shoulder) / 2, 1 - elbow, 0.023))
        joint("Hand" + side, "Elbow" + side, (a * reach, 1 - wrist, 0.065))
        joint("Thigh" + side, "Pelvis", (a * 0.036 * hip_width, 0.532, 0))
        joint("Knee" + side, "Thigh" + side, (a * 0.034 * hip_width, 0.278, 0))
        joint("Foot" + side, "Knee" + side, (a * 0.028 * hip_width, 0.051, 0))
        ch.sockets["Grip" + side] = ("Hand" + side, [0, -0.042, 0.01])
    joint("HairRoot", "Head", (0, 0.87, -0.065))
    joint("HairTip", "HairRoot", (0, 0.67, -0.12))
    joint("Drape", "Pelvis", (0, 0.53, 0))
    ch.sockets["Crown"] = ("Head", [0, 0.135, 0])
    ch.colliders = [
        {"joint": "Chest", "type": "sphere", "radius": 0.069 * h},
        {"joint": "Pelvis", "type": "sphere", "radius": 0.079 * h},
    ]
    body = torso_binding(waist)
    ch.surface(
        "NeckBase",
        loft(
            [(0.105, 0, 0, 0.023, 0.022), (0.16, 0, 0, 0.023, 0.024), (0.215, 0, 0, 0.046, 0.039)]
        ),
        tone,
        body,
        material="skin",
    )
    ch.surface(
        "Undersuit",
        loft(
            [
                (0.189, 0, 0, 0.042, 0.025),
                (0.235, 0, 0, 0.051 * width, 0.037),
                (0.34, 0, 0, 0.043 * waist_width, 0.033 * waist_ratio),
                (0.443, 0, 0, 0.063 * hip_width, 0.044 * hip_ratio),
                (0.48, 0, 0, 0.05 * hip_ratio, 0.033 * hip_ratio),
            ]
        ),
        cloth,
        body,
    )
    headrows = [
        (0.001, 0, -0.004, 0.007, 0.014),
        (0.011, 0, -0.005, 0.034, 0.041),
        (0.029, 0, -0.005, 0.049, 0.055),
        (0.055, 0, -0.006, 0.055, 0.061),
        (0.083, 0, -0.006, 0.053, 0.061),
        (0.102, 0, -0.004, 0.044, 0.053),
        (0.12, 0, 0.005, 0.035, 0.043),
        (chin - 0.006, 0, 0.020, 0.021, 0.027),
        (chin, 0, 0.029, 0.009, 0.011),
        (chin + 0.002, 0, 0.029, 0.002, 0.003),
    ]
    head = swept_surface(headrows, 132, 192) if better else loft(headrows, 132, 192)
    head[:, :, 0] *= d["jaw"] if male else 1
    if s:
        face = s.head(head)
    else:
        x, y, z = head.transpose(2, 0, 1)
        head[:, :, 2] += (
            np.exp(-((x / 0.007) ** 2) - ((y - 0.909) / 0.017) ** 2) * 0.014 * smooth(z / 0.035)
        )
        face = None if real_profile else bake(
            head, 1024, 640, lambda *args: authored_face(*args, tone, hair, d.get("brow", 0.23))
        )
    ch.surface(
        "Face",
        head,
        WHITE,
        "Head",
        face,
        "skin",
        "fitted portrait and inferred cranium" if s else "generated",
    )
    ch.surface(
        "Chignon",
        egg([0, 0.962, -0.048], [0.043, 0.046, 0.043]),
        WHITE,
        "Head",
        studio_strands(hair) if better else lacquer(hair),
        "hair",
    )
    ch.surface(
        "CrownBand", egg([0, 0.973, -0.046], [0.044, 0.005, 0.045]), GOLD, "Head", material="gold"
    )
    for i in range(11):
        a = (i - 5) / 5
        length = d["length"] - 0.098 * abs(a) + 0.018 * np.sin(i * 4)
        taper = length - 0.035
        # Keep the sweep rings ordered when the Real Human hair slider shortens a tress.
        bend = min(0.356, taper - 0.005) if real_profile else 0.356
        rows = [
            (0.049, a * 0.036, -0.042, 0.016, 0.018),
            (0.14, a * 0.046, -0.059, 0.014, 0.024),
            (0.242, a * 0.05, -0.099, 0.014, 0.02),
            (bend, a * 0.053, -0.121, 0.012, 0.014),
            (taper, a * 0.04, -0.146, 0.008, 0.009),
            (length, a * 0.037, -0.143, 0.001, 0.001),
        ]
        if d.get("tie"):
            rows = [
                (t, x * (0.38 if t > 0.2 else 0.87), z, rx * 0.8, rz) for t, x, z, rx, rz in rows
            ]
        ch.surface(
            f"Tress{i:02d}",
            sweep_tress(rows, i, female=real_female, lod=1) if real_profile else (swept_surface(rows, 38, 14) if better else loft(rows, 38, 14)),
            WHITE,
            [("Head", 0.09), ("HairRoot", 0.23), ("HairTip", 0.45)],
            strand_albedo(hair + i % 4 * 3, i, female=real_female, lod=1) if real_profile else (studio_strands(hair + i % 4 * 3, i * 0.57) if better else lacquer(hair + i % 4 * 3)),
            "hair",
        )
    for a in (-1, 1):
        for i in range(3):
            r = 0.0016 - 0.00038 * i
            ch.surface(
                f"Temple{a}_{i}",
                (swept_surface if better else loft)(
                    [
                        (0.035, a * 0.033, 0.035, r, r),
                        (0.076, a * (0.041 + 0.002 * i), 0.027, r, r),
                        (0.12, a * (0.042 + 0.003 * i), 0.016, r * 0.7, r),
                        (0.197 + i * 0.018, a * (0.062 + 0.003 * i), 0.048, 0.0002, 0.0002),
                    ],
                    24,
                    8,
                ),
                hair + 9,
                "Head",
                material="hair",
            )

    def depth(t, r):
        return s.depth_at(t) if s else r

    robe = loft(
        [
            (0.148, 0, 0, 0.027, 0.026),
            (top - 0.026, 0, 0, shoulder * 0.68, 0.04),
            (top - 0.012, 0, 0, shoulder * 0.93, 0.048),
            (top + 0.009, 0, 0, shoulder + 0.009, 0.049),
            (0.251, 0, 0, 0.068 * width, depth(0.251, 0.056)),
            (waist, 0, 0, 0.054 * waist_width, depth(waist, 0.046 * waist_ratio)),
            (0.45, 0, 0, 0.084 * hip_width * lower_robe, depth(0.45, 0.066 * hip_ratio * lower_robe)),
            (0.68, 0, 0, 0.117 * width * ((1 + hem_ratio) / 2) * lower_robe, depth(0.68, 0.096 * ((1 + hem_ratio) / 2) * lower_robe)),
            (hem, 0, 0, 0.174 * width * hem_ratio * lower_robe, depth(hem, 0.112 * hem_ratio * lower_robe)),
        ],
        110,
        128,
        0.033,
    )
    if s:
        s.train(robe)
    observed = "projected frontal garment with inferred sides" if s else "generated"
    ch.surface(
        "OuterRobe",
        robe,
        WHITE,
        body + [("Drape", 0.75)],
        s.robe(robe) if s else (studio_brocade(cloth, collar=True) if better else brocade(cloth)),
        "silk",
        observed,
    )
    if d.get("mantle"):
        cape = loft(
            [
                (0.167, 0, -0.012, 0.043, 0.048),
                (0.194, 0, -0.008, 0.125, 0.062),
                (0.225, 0, 0, 0.157, 0.079),
                (0.27, 0, 0, 0.165, 0.084),
            ],
            40,
            108,
            0.05,
        )
        ch.surface("Mantle", cape, WHITE, body, brocade_for(d["mantle"]))
    if male:
        ch.surface(
            "Sash",
            loft(
                [
                    (waist - 0.024, 0, 0, 0.071 * waist_width, 0.057 * waist_ratio),
                    (waist + 0.018, 0, 0, 0.071 * waist_width, 0.057 * waist_ratio),
                ]
            ),
            [58, 46, 60],
            "Spine",
        )
        ch.surface(
            "Medallion",
            egg([0, 1 - waist, 0.06 * waist_ratio], [0.021, 0.021, 0.009]),
            GOLD,
            "Spine",
            material="gold",
        )
    for side, a in (("L", 1), ("R", -1)):
        upper, lower, hand = ["Arm" + side, "Elbow" + side, "Hand" + side]
        weights = [
            ("Chest", top - 0.025),
            (upper, top + 0.037),
            (upper, elbow - 0.04),
            (lower, elbow + 0.045),
            (hand, wrist + 0.012),
        ]
        ch.surface(
            "ArmBase" + side,
            loft(
                [
                    (top, a * shoulder, 0, 0.016 * upper_arm, 0.019 * upper_arm),
                    (top + 0.04, a * shoulder, 0.003, 0.019 * upper_arm, 0.021 * upper_arm),
                    (elbow, a * (shoulder + reach) / 2, 0.016, 0.014 * upper_arm, 0.017 * upper_arm),
                    (wrist - 0.085, a * reach, 0.038, 0.015, 0.016),
                    (wrist + 0.016, a * reach, 0.086, 0.009, 0.008),
                ]
            ),
            tone,
            weights,
            material="skin",
        )
        # The palm is pitched forward of the wrist. Follow it through the
        # open cuff; the old straight bell cut through the heel of the hand.
        # A narrower bell needs its centre closer to the hand, not more fabric.
        cuff_z = 0.053
        if real_profile:
            cuff_z += 0.013 + max(1 - cuff_ratio, 0) * 0.055
        sleeve = loft(
            [
                (top - 0.013, a * (shoulder - 0.012), 0, 0.007, 0.013),
                (top + 0.002, a * (shoulder - 0.002), 0, 0.022 * upper_arm, 0.029 * upper_arm),
                (top + 0.023, a * shoulder, 0, 0.028 * upper_arm, 0.042 * upper_arm),
                (elbow, a * (shoulder + reach) / 2, 0.016, 0.035 * upper_arm, 0.045 * upper_arm),
                (wrist, a * reach, cuff_z, 0.042 * cuff_ratio, 0.047 * cuff_ratio),
                (wrist + 0.026, a * (reach + 0.011), cuff_z, 0.045 * cuff_ratio, 0.042 * cuff_ratio),
            ],
            54,
            56,
            0.035,
        )
        ch.surface(
            "Sleeve" + side,
            sleeve,
            WHITE,
            weights,
            s.robe(sleeve, True) if s else brocade_for(cloth),
            "silk",
            observed,
        )
        if s:
            # Open trailing panels behind the bell cuffs.
            skirt = loft(
                [
                    (elbow, a * 0.099, -0.012, 0.018, 0.026),
                    (wrist, a * 0.135, -0.012, 0.044, 0.083),
                    (0.704, a * 0.132, -0.032, 0.039, 0.073),
                    (0.85, a * 0.154, -0.07, 0.003, 0.006),
                ],
                56,
                48,
                0.068,
            )
            ch.surface(
                "OverSleeve" + side,
                skirt,
                WHITE,
                [(lower, elbow), ("Drape", 0.69)],
                s.robe(skirt, True),
                "silk",
                observed,
            )
        ch.surface(
            "Palm" + side,
            egg([a * reach, 1 - wrist - 0.027, 0.093], [0.013, 0.026, 0.008]),
            tone,
            hand,
            material="skin",
        )
        for i in range(5):
            ch.surface(
                f"Digit{side}{i}",
                egg(
                    [a * (reach + (i - 2) * 0.005), 1 - wrist - 0.047 + 0.004 * abs(i - 2), 0.095],
                    [0.0026, 0.013 - 0.0014 * abs(i - 2), 0.003],
                ),
                tone,
                hand,
                material="skin",
            )
        leg = [
            ("Thigh" + side, 0.55),
            ("Thigh" + side, 0.68),
            ("Knee" + side, 0.76),
            ("Knee" + side, 0.91),
            ("Foot" + side, 0.963),
        ]
        ch.surface(
            "Leg" + side,
            loft(
                [
                    (0.427, a * 0.033 * hip_width, 0, 0.03 * leg_girth, 0.033 * leg_girth),
                    (0.65, a * 0.034 * hip_width, 0, 0.025 * leg_girth, 0.026 * leg_girth),
                    (0.73, a * 0.034 * hip_width, 0, 0.02 * leg_girth, 0.023 * leg_girth),
                    (0.814, a * 0.033 * hip_width, 0, 0.024 * leg_girth, 0.024 * leg_girth),
                    (0.98, a * 0.028 * hip_width, 0, 0.017, 0.017),
                ]
            ),
            cloth,
            leg,
        )
        ch.surface(
            "Slipper" + side,
            egg([a * 0.028 * hip_width, 0.019, 0.015], [0.023, 0.019, 0.049]),
            cloth,
            "Foot" + side,
        )
    return ch
