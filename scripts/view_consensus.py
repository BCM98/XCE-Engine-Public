"""Transfer visible hair and garment evidence between registered, upright RGBA views."""

import cv2 as cv
import numpy as np

RECIPE = {
    "id": "xce.segment.orbit-vote",
    "version": "0.2.0",
    "k": 5,
    "height_scale": 190,
    "max_distance": 28,
    "stride": 73,
    "min_votes": 4,
    "hair_lab_radius": 6,
    "min_seed_pixels": 12,
    "review": "REVIEW_REQUIRED",
}


def features(rgba):
    # Same orthographic crop and lighting, fixed vertical pivot. No screen X prior.
    valid = rgba[:, :, 3] > 0
    y, x = np.nonzero(valid)
    colors = cv.cvtColor(rgba[:, :, :3], cv.COLOR_RGB2LAB)[y, x]
    return valid, np.column_stack((colors, y * RECIPE["height_scale"] / len(rgba))).astype("f4")


class OrbitVote:
    def __init__(self, front, ids):
        self.shape = front.shape
        valid, points = features(front)
        labels = ids[valid]
        sample = np.flatnonzero(front[:, :, 3][valid] == 255)[:: RECIPE["stride"]]
        if len(sample) < RECIPE["k"] or not {1, 4}.issubset(set(labels[sample])):
            raise ValueError("incomplete frontal seed")
        self.knn = cv.ml.KNearest_create()
        self.knn.train(points[sample], cv.ml.ROW_SAMPLE, labels[sample].astype("f4"))

        interior = cv.erode(np.uint8(ids == 1), np.ones((3, 3), np.uint8))
        self.hair = cv.ml.KNearest_create()
        samples = points[interior[valid] > 0, :3][:: RECIPE["stride"]]
        if not len(samples):
            raise ValueError("empty hair seed")
        self.hair.train(samples, cv.ml.ROW_SAMPLE, np.ones(len(samples), np.float32))

    def apply(self, rgba, ids):
        if rgba.shape != self.shape or ids.shape != rgba.shape[:2]:
            raise ValueError("unaligned views")
        visible, points = features(rgba)
        if not len(points):
            raise ValueError("empty view")
        _, _, votes, d2 = self.knn.findNearest(points, RECIPE["k"])
        out = ids[visible].copy()
        supported = d2[:, -1] <= RECIPE["max_distance"] ** 2
        for label in (1, 4):
            hit = supported & ((votes == label).sum(1) >= RECIPE["min_votes"])
            out[hit] = label
        updated = ids.copy()
        updated[visible] = out
        # Extend down visible connected strands even when frontal vertical support ends.
        _, _, _, dist = self.hair.findNearest(points[:, :3], 1)
        candidate = np.zeros(ids.shape, np.uint8)
        candidate[visible] = dist[:, 0] <= RECIPE["hair_lab_radius"] ** 2
        count, component = cv.connectedComponents(candidate)
        seeds = np.bincount(component[updated == 1], minlength=count)
        seeds[0] = 0
        updated[seeds[component] >= RECIPE["min_seed_pixels"]] = 1
        return updated
