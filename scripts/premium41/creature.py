"""Cloud fox. Quadruped rig and a tapered sweep along a spine curve."""

import numpy as np

from .mesh import Character, egg, grid, loft, normalize


def sweep(controls):
    u, t = grid(48, 36)
    a = np.array(controls)
    y, z, r = [np.interp(t, a[:, 0], col) for col in a.T[1:]]
    dy, dz = normalize(np.stack([np.gradient(y, axis=0), np.gradient(z, axis=0)], 2)).transpose(
        2, 0, 1
    )
    return np.stack([r * np.sin(u), y + dz * r * np.cos(u), z - dy * r * np.cos(u)], 2)


def fox(d):
    ch = Character(d["height"])
    fur = d["coat"]
    ivory = [245, 227, 195]
    gold = [249, 174, 76]
    dark = [42, 28, 45]
    ch.bone("Body", None, (0, 0.39, 0))
    ch.bone("Head", "Body", (0, 0.53, 0.192))
    ch.bone("Tail", "Body", (0, 0.44, -0.196))
    ch.sockets["Collar"] = ("Head", [0, 0, 0.075])

    def oval(name, center, radii, tone, joint):
        ch.surface(name, egg(center, radii), tone, joint, material="fur")

    oval("Barrel", [0, 0.4, 0], [0.132, 0.154, 0.283], fur, "Body")
    oval("Breast", [0, 0.46, 0.181], [0.136, 0.183, 0.136], ivory, "Body")
    oval("Ruff", [0, 0.536, 0.203], [0.153, 0.121, 0.146], ivory, "Head")
    oval("Skull", [0, 0.656, 0.226], [0.178, 0.153, 0.152], fur, "Head")
    oval("Muzzle", [0, 0.595, 0.337], [0.094, 0.058, 0.095], ivory, "Head")
    oval("Nose", [0, 0.615, 0.429], [0.032, 0.019, 0.018], dark, "Head")
    oval("Gem", [0, 0.72, 0.367], [0.016, 0.032, 0.01], gold, "Head")
    oval("Pendant", [0, 0.48, 0.335], [0.034, 0.051, 0.013], gold, "Body")
    for a, k in [(1, "L"), (-1, "R")]:
        for limb, z in [("Front", 0.167), ("Rear", -0.167)]:
            name = limb + k
            x = a * 0.078
            ch.bone(name, "Body", (x, 0.419, z))
            ch.surface(
                name + "Leg",
                loft(
                    [
                        (0.564, x, z, 0.055, 0.077),
                        (0.738, x, z - 0.017, 0.044, 0.051),
                        (0.916, x, z, 0.027, 0.034),
                        (0.95, x, z, 0.032, 0.035),
                    ]
                ),
                fur,
                name,
                material="fur",
            )
            oval(name + "Paw", [x, 0.046, z + 0.015], [0.05, 0.046, 0.074], ivory, name)
        oval("Cheek" + k, [a * 0.091, 0.593, 0.312], [0.093, 0.058, 0.05], ivory, "Head")
        oval("Eye" + k, [a * 0.083, 0.668, 0.354], [0.03, 0.036, 0.022], dark, "Head")
        oval("Iris" + k, [a * 0.082, 0.663, 0.373], [0.016, 0.023, 0.007], [72, 173, 157], "Head")
        oval("Pupil" + k, [a * 0.082, 0.666, 0.379], [0.008, 0.019, 0.004], dark, "Head")
        oval("Glint" + k, [a * 0.075, 0.677, 0.383], [0.007, 0.007, 0.003], ivory, "Head")
        for layer, color, delta in [("Ear", fur, 0), ("Inner", [190, 84, 71], 0.046)]:
            ch.surface(
                layer + k,
                loft(
                    [
                        (0.045 + delta, a * 0.169, 0.204 + delta, 0.003, 0.003),
                        (0.195, a * 0.122, 0.21 + delta, 0.068 - delta * 0.5, 0.055 - delta * 0.42),
                        (0.284 - delta, a * 0.103, 0.218 + delta, 0.063, 0.049 - delta * 0.4),
                    ]
                ),
                color,
                "Head",
                material="fur",
            )
    ch.surface(
        "Brush",
        sweep(
            [
                (0, 0.389, -0.16, 0.04),
                (0.42, 0.49, -0.366, 0.104),
                (0.8, 0.688, -0.398, 0.136),
                (1, 0.821, -0.341, 0.09),
            ]
        ),
        fur,
        "Tail",
        material="fur",
    )
    ch.surface(
        "Tip",
        sweep([(0, 0.776, -0.368, 0.103), (0.45, 0.855, -0.312, 0.084), (1, 0.934, -0.194, 0.003)]),
        ivory,
        "Tail",
        material="fur",
    )
    return ch
