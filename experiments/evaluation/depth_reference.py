"""Evaluator-only geometry for scoring the common stereo-depth procedure (M2-DPT01, #88).

Offline evaluation code only. The depth procedure (``packages/depth``) never imports this
module, and nothing here feeds pixel or sample selection. It builds two kinds of surface
reference for the fixed-pose development frame sets of #87:

- **Analytic scene surfaces.** The rendered world's own primitives (wall and roof boxes,
  windows, the flood-water boxes, the staging pad, awnings, tree trunks and canopies, the
  ground plane), parsed from the exact world SDF that was rendered (its hash must match the
  frame set's ``capture.json``). Ray-casting them through the commanded rig pose gives the
  exact optical depth of every pixel that sees no person. It measures the disparity error on
  real renders.
- **Person surface envelopes.** People are rigged meshes, so their exact visible surface is
  not reconstructed here. Each person is instead bounded by a vertical cylinder from the
  support point up to the asset height (radius by pose, below). The visible person-surface
  point seen through a pixel then lies on that pixel's ray, inside the cylinder: the
  ray/cylinder interval brackets the true depth. Scores built on it are bounds, not exact
  errors. The actor support point itself is a *separate* reference: it is not a visible
  surface point and is reported apart.

The camera pose is the commanded fixed pose (``poses.json``): the rig's model origin at
``xyz`` with yaw ``yaw_rad`` and the body level, x500's ``base_link`` 0.24 m above the model
origin, and the calibrated ``base_link`` → optical transform.
"""

import json
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import numpy as np

BASE_LINK_ABOVE_MODEL_ORIGIN_M = 0.24
"""x500_base's ``<pose>0 0 .24 0 0 0</pose>`` (PX4 v1.17.0), as in check_stereo_calibration."""

ENVELOPE_RADIUS_M = {"standing": 0.40, "sitting": 0.75}
"""Evaluator envelope radius around the support point, by the asset's pose. Generous on
purpose: a sitting person's legs reach out from the support point. Checked against the
owner-checked reference boxes (see the M2-DPT01 evidence)."""
ENVELOPE_TOP_MARGIN_M = 0.10
ENVELOPE_OFFSET_LOCAL_M = {"male_visitor": (0.10, 1.05)}
"""Mesh offset from the actor's model origin, in the actor's own frame (x forward, y left).
The ``Male visitor`` mesh stands about 1 m to the side of its origin: measured from the 16
owner-checked boxes of its two placements (median of the box-bottom back-projections onto its
support plane; the other assets sit within 0.3 m of their origin). Without it, its envelope
would miss the rendered person."""


@dataclass(frozen=True)
class Primitive:
    name: str
    kind: str  # box | cylinder | sphere | plane
    centre: np.ndarray  # world, metres
    yaw: float  # about world z
    size: np.ndarray  # box: full sizes; cylinder: (radius, length); sphere: (radius,)


def _floats(text: str) -> list[float]:
    return [float(v) for v in text.split()]


def load_world_primitives(sdf_path: Path) -> list[Primitive]:
    """Every visual primitive of the world's static models; ``<include>``d people excluded.

    Model poses carry only a yaw and visual poses only a translation in the generated worlds;
    anything else is refused rather than silently mis-modelled.
    """

    root = ET.parse(sdf_path).getroot()
    world = root.find("world")
    prims: list[Primitive] = []
    for model in world.findall("model"):
        mpose = _floats(model.findtext("pose", "0 0 0 0 0 0"))
        if abs(mpose[3]) > 1e-9 or abs(mpose[4]) > 1e-9:
            raise ValueError(f"model {model.get('name')}: roll/pitch not supported")
        myaw = mpose[5]
        c, s = math.cos(myaw), math.sin(myaw)
        for link in model.findall("link"):
            for visual in link.findall("visual"):
                vpose = _floats(visual.findtext("pose", "0 0 0 0 0 0"))
                if any(abs(v) > 1e-9 for v in vpose[3:]):
                    raise ValueError(f"visual {visual.get('name')}: rotation not supported")
                local = np.array(vpose[:3])
                centre = np.array(
                    [
                        mpose[0] + c * local[0] - s * local[1],
                        mpose[1] + s * local[0] + c * local[1],
                        mpose[2] + local[2],
                    ]
                )
                geometry = visual.find("geometry")
                name = f"{model.get('name')}/{visual.get('name')}"
                if (box := geometry.find("box")) is not None:
                    size = np.array(_floats(box.findtext("size")))
                    prims.append(Primitive(name, "box", centre, myaw, size))
                elif (cyl := geometry.find("cylinder")) is not None:
                    size = np.array([float(cyl.findtext("radius")), float(cyl.findtext("length"))])
                    prims.append(Primitive(name, "cylinder", centre, myaw, size))
                elif (sphere := geometry.find("sphere")) is not None:
                    prims.append(
                        Primitive(
                            name,
                            "sphere",
                            centre,
                            0.0,
                            np.array([float(sphere.findtext("radius"))]),
                        )
                    )
                elif geometry.find("plane") is not None:
                    prims.append(Primitive(name, "plane", centre, 0.0, np.zeros(0)))
    return prims


def _quat_matrix(q: dict) -> np.ndarray:
    x, y, z, w = q["x"], q["y"], q["z"], q["w"]
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def camera_pose(rig_pose: dict, calibration: dict, camera: str = "left") -> tuple:
    """``(R_world_optical, t_world_optical)`` for a fixed rig pose from ``poses.json``."""

    frame = calibration["frames"][camera]
    body = calibration["frames"]["body"]
    ext = next(
        e
        for e in calibration["extrinsics"]
        if e["parent_frame"] == body and e["child_frame"] == frame
    )
    x, y, z = rig_pose["xyz"]
    yaw = rig_pose["yaw_rad"]
    c, s = math.cos(yaw), math.sin(yaw)
    r_world_body = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
    t_world_body = np.array([x, y, z + BASE_LINK_ABOVE_MODEL_ORIGIN_M])
    r_body_cam = _quat_matrix(ext["rotation_xyzw"])
    t_body_cam = np.array([ext["translation_m"][k] for k in ("x", "y", "z")])
    return r_world_body @ r_body_cam, r_world_body @ t_body_cam + t_world_body


def pixel_directions(us: np.ndarray, vs: np.ndarray, intrinsics: dict) -> np.ndarray:
    """Optical-frame ray directions with unit z: the ray parameter is the optical depth."""

    return np.stack(
        [
            (np.asarray(us, float) - intrinsics["cx_px"]) / intrinsics["fx_px"],
            (np.asarray(vs, float) - intrinsics["cy_px"]) / intrinsics["fy_px"],
            np.ones(np.shape(us)),
        ],
        axis=-1,
    )


def _hit_box(o: np.ndarray, d: np.ndarray, p: Primitive) -> np.ndarray:
    c, s = math.cos(p.yaw), math.sin(p.yaw)
    rot = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1.0]])  # world → box
    lo_local = (o - p.centre) @ rot.T
    dl = d @ rot.T
    half = p.size / 2
    with np.errstate(divide="ignore", invalid="ignore"):
        t1 = (-half - lo_local) / dl
        t2 = (half - lo_local) / dl
    tmin = np.nanmax(np.minimum(t1, t2), axis=-1)
    tmax = np.nanmin(np.maximum(t1, t2), axis=-1)
    hit = (tmax >= tmin) & (tmax > 0)
    t = np.where(tmin > 0, tmin, tmax)
    return np.where(hit, t, np.inf)


def _hit_vertical_cylinder(o, d, centre, radius, z0, z1) -> tuple[np.ndarray, np.ndarray]:
    """Entry and exit parameters of rays through a finite vertical cylinder (inf if missed)."""

    ox, oy = o[0] - centre[0], o[1] - centre[1]
    dx, dy, dz = d[..., 0], d[..., 1], d[..., 2]
    a = dx * dx + dy * dy
    b = 2 * (ox * dx + oy * dy)
    cc = ox * ox + oy * oy - radius * radius
    disc = b * b - 4 * a * cc
    with np.errstate(divide="ignore", invalid="ignore"):
        sq = np.sqrt(np.maximum(disc, 0))
        ta, tb = (-b - sq) / (2 * a), (-b + sq) / (2 * a)
        za, zb = (z0 - o[2]) / dz, (z1 - o[2]) / dz
    side_in, side_out = np.where(disc >= 0, ta, np.inf), np.where(disc >= 0, tb, -np.inf)
    vertical = a < 1e-12  # parallel to the axis: inside the radius for its whole length, or not
    side_in = np.where(vertical, np.where(cc <= 0, -np.inf, np.inf), side_in)
    side_out = np.where(vertical, np.where(cc <= 0, np.inf, -np.inf), side_out)
    cap_in, cap_out = np.minimum(za, zb), np.maximum(za, zb)
    t_in = np.maximum(side_in, cap_in)
    t_out = np.minimum(side_out, cap_out)
    hit = (t_out >= t_in) & (t_out > 0)
    return np.where(hit, np.maximum(t_in, 0), np.inf), np.where(hit, t_out, np.inf)


def _hit_sphere(o, d, p: Primitive) -> np.ndarray:
    oc = o - p.centre
    a = np.sum(d * d, axis=-1)
    b = 2 * (d @ oc)
    cc = oc @ oc - p.size[0] ** 2
    disc = b * b - 4 * a * cc
    with np.errstate(invalid="ignore"):
        t = (-b - np.sqrt(np.maximum(disc, 0))) / (2 * a)
    return np.where((disc >= 0) & (t > 0), t, np.inf)


def _hit_plane(o, d, p: Primitive) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (p.centre[2] - o[2]) / d[..., 2]
    return np.where(t > 0, t, np.inf)


def raycast(prims: list[Primitive], origin: np.ndarray, dirs_world: np.ndarray):
    """First hit of every ray: ``(t, primitive index)``; ``t`` is inf and index -1 for none."""

    best = np.full(dirs_world.shape[:-1], np.inf)
    index = np.full(dirs_world.shape[:-1], -1)
    for i, p in enumerate(prims):
        if p.kind == "box":
            t = _hit_box(origin, dirs_world, p)
        elif p.kind == "cylinder":
            half = p.size[1] / 2
            t, _ = _hit_vertical_cylinder(
                origin, dirs_world, p.centre, p.size[0], p.centre[2] - half, p.centre[2] + half
            )
        elif p.kind == "sphere":
            t = _hit_sphere(origin, dirs_world, p)
        else:
            t = _hit_plane(origin, dirs_world, p)
        closer = t < best
        best = np.where(closer, t, best)
        index = np.where(closer, i, index)
    return best, index


@dataclass(frozen=True)
class Envelope:
    """Evaluator-only bound of one person's visible surface; not an exact surface."""

    target_id: str
    asset: str
    support: np.ndarray  # actor support point (world), a separate reference
    axis: np.ndarray  # the envelope's vertical axis (world x, y), the mesh's own centre
    radius_m: float
    top_m: float  # world z of the envelope top

    def interval(self, origin: np.ndarray, dirs_world: np.ndarray):
        return _hit_vertical_cylinder(
            origin, dirs_world, self.axis, self.radius_m, self.support[2], self.top_m
        )


def load_envelopes(truth_path: Path, assets_path: Path) -> list[Envelope]:
    truth = json.loads(Path(truth_path).read_text())
    assets = json.loads(Path(assets_path).read_text())["people"]
    out = []
    for target in truth["targets"]:
        position = target["position_m"]
        support = np.array([position["east_m"], position["north_m"], position["up_m"]])
        pose = assets[target["asset"]]["pose"]
        ox, oy = ENVELOPE_OFFSET_LOCAL_M.get(target["asset"], (0.0, 0.0))
        c, s = math.cos(target["yaw_rad"]), math.sin(target["yaw_rad"])
        axis = np.array([support[0] + c * ox - s * oy, support[1] + s * ox + c * oy])
        out.append(
            Envelope(
                target["target_id"],
                target["asset"],
                support,
                axis,
                ENVELOPE_RADIUS_M[pose],
                support[2] + target["height_m"] + ENVELOPE_TOP_MARGIN_M,
            )
        )
    return out


def project(points_world: np.ndarray, r_wc: np.ndarray, t_wc: np.ndarray, intrinsics: dict):
    """World points into pixel coordinates (OpenCV convention) and optical depth."""

    cam = (np.atleast_2d(points_world) - t_wc) @ r_wc
    z = cam[:, 2]
    u = intrinsics["fx_px"] * cam[:, 0] / z + intrinsics["cx_px"]
    v = intrinsics["fy_px"] * cam[:, 1] / z + intrinsics["cy_px"]
    return u, v, z


def envelope_box(env: Envelope, r_wc, t_wc, intrinsics, segments: int = 16):
    """The envelope's projected bounding box in the source image's continuous pixel
    coordinates (origin at the top-left image corner, as the detector's boxes), or None if
    any part is behind the camera."""

    angles = np.linspace(0, 2 * math.pi, segments, endpoint=False)
    ring = np.stack([np.cos(angles), np.sin(angles), np.zeros_like(angles)], -1) * env.radius_m
    base = np.array([env.axis[0], env.axis[1], env.support[2]])
    pts = np.concatenate([base + ring, base + ring + np.array([0, 0, env.top_m - base[2]])])
    u, v, z = project(pts, r_wc, t_wc, intrinsics)
    if np.any(z <= 0.1):
        return None
    # Pixel index i is centred on i in the intrinsics and covers [i, i + 1) in box coordinates.
    return {
        "x_px": float(u.min() + 0.5),
        "y_px": float(v.min() + 0.5),
        "width_px": float(u.max() - u.min()),
        "height_px": float(v.max() - v.min()),
    }
