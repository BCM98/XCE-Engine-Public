"""Offline XCE inventory. Reading this module never probes or installs a tool."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Iterable, Mapping
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Tool:
    id: str
    title: str
    flow: str
    url: str
    role: str
    mode: str = "manual"
    reason: str = "No reviewed automatic XCE installer for this tool."
    host: str = ""


TOOLS = (
    Tool("mpfb2", "MPFB2", "geometry", "https://github.com/makehumancommunity/mpfb2",
         "Author editable human anatomy.", "manual",
         "XCE already includes CC0 MPFB anatomy, not the MPFB2 Blender extension.", "blender"),
    Tool("makehuman", "MakeHuman", "geometry", "https://www.makehumancommunity.org/",
         "Alternative human anatomy authoring.", "manual", "Alternative to MPFB2, not a second required body generator."),
    Tool("rigify", "Rigify", "geometry", "https://extensions.blender.org/add-ons/rigify/",
         "Author advanced rigs.", "manual", "Blender extension; XCE native rigs do not require it.", "blender"),
    Tool("opensubdiv", "OpenSubdiv", "geometry", "https://github.com/PixarAnimationStudios/OpenSubdiv",
         "Subdivision surface implementation.", "manual", "A host may already provide subdivision; not an XCE download.", "blender"),
    Tool("instant-meshes", "Instant Meshes", "geometry", "https://github.com/wjakob/instant-meshes", "Retopology authoring."),
    Tool("meshlab", "MeshLab", "geometry", "https://www.meshlab.net/", "Mesh repair and inspection."),
    Tool("open3d", "Open3D", "geometry", "https://www.open3d.org/", "Spatial geometry processing."),
    Tool("trimesh", "trimesh", "geometry", "https://github.com/mikedh/trimesh", "Programmatic mesh analysis."),
    Tool("material-maker", "Material Maker", "material", "https://www.materialmaker.org/", "Procedural PBR materials."),
    Tool("armorpaint", "ArmorPaint", "material", "https://github.com/armory3d/armorpaint",
         "3D texture painting.", "manual", "Source is listed; XCE does not redistribute a commercial build."),
    Tool("gimp", "GIMP", "material", "https://www.gimp.org/", "Image and texture editing."),
    Tool("krita", "Krita", "material", "https://krita.org/", "Texture painting."),
    Tool("openimageio", "OpenImageIO", "material", "https://github.com/AcademySoftwareFoundation/OpenImageIO", "Image processing."),
    Tool("opencolorio", "OpenColorIO", "material", "https://opencolorio.org/", "Color management."),
    Tool("openexr", "OpenEXR", "material", "https://openexr.com/", "HDR image interchange."),
    Tool("opencv", "OpenCV", "review-export", "https://opencv.org/", "Reference image processing.", "factory",
         "Factory provides the reviewed opencv-contrib-python build; no second OpenCV download."),
    Tool("mediapipe", "MediaPipe", "review-export", "https://github.com/google-ai-edge/mediapipe",
         "Face/body landmarks.", "manual", "Source adapters require a compatible wheel and model weights, not in Public Factory."),
    Tool("freemocap", "FreeMoCap", "review-export", "https://github.com/freemocap/freemocap", "Camera-based motion capture."),
    Tool("gltf-transform", "glTF Transform", "review-export", "https://gltf-transform.dev/", "glTF/GLB transformations."),
    Tool("meshoptimizer", "meshoptimizer", "review-export", "https://github.com/zeux/meshoptimizer", "Mesh/GLB optimization."),
    Tool("draco", "Draco", "review-export", "https://github.com/google/draco", "Geometry compression."),
    Tool("ktx-software", "KTX Software", "review-export", "https://github.com/KhronosGroup/KTX-Software", "GPU texture compression."),
    Tool("gltf-validator", "glTF Validator", "review-export", "https://github.com/KhronosGroup/glTF-Validator",
         "glTF validation.", "manual", "Not equivalent to internal animation checks or loading a file in Godot."),
)
BY_ID = {row.id: row for row in TOOLS}
DEFAULT_SELECTION = ("opencv",)
STATES = {"present", "missing", "incompatible", "wrong_arch", "failed_probe", "unknown"}
PUBLIC_TARGETS = frozenset(("Windows-x64", "macOS-arm64", "macOS-x64"))
FACTORY_IDS = ("numpy", "scipy", "opencv-contrib-python", "moderngl", "glcontext")
EXTRA_ALIASES = {
    "mpfb": "mpfb2", "cv2": "opencv", "opencvpython": "opencv", "opencvcontribpython": "opencv",
    "meshopt": "meshoptimizer", "ktx": "ktx-software", "ktx2": "ktx-software",
    "khronosgltfvalidator": "gltf-validator", "blender": "blender",
}
BUNDLED_RELATED = {"mpfb2": "CC0 anatomy data included; the Blender extension is not bundled.",
                   "makehuman": "XCE already has editable procedural and MPFB-derived bodies.",
                   "rigify": "XCE has native rig tiers; Rigify is a distinct authoring extension."}


def _key(label: str) -> str:
    if not isinstance(label, str) or not label or len(label) > 120:
        raise ValueError("Expected a known tool name or canonical tool ID")
    return re.sub(r"[^a-z0-9]", "", label.lower())


ALIASES = {**{_key(row.id): row.id for row in TOOLS}, **EXTRA_ALIASES}


def normalize_selection(labels: Iterable[str] | None = None) -> tuple[str, ...]:
    if labels is None:
        return DEFAULT_SELECTION
    if isinstance(labels, str):
        labels = (labels,)
    values = set()
    for value in labels:
        ident = ALIASES.get(_key(value))
        if ident is None:
            raise ValueError("Unknown tool selection: " + value)
        values.add(ident)
    # Stable registry order; optional Blender host is not one of the 23.
    return tuple(x for x in (*BY_ID, "blender") if x in values)


def observed_state(checks: Mapping[str, object], ident: str) -> str:
    observation = checks.get(ident)
    state = observation.get("state") if isinstance(observation, Mapping) else observation
    return state if isinstance(state, str) and state in STATES else "unknown"


def catalog_report(target: str = "source", installed: Mapping[str, object] | None = None,
                   capabilities: Mapping[str, str] | None = None) -> dict:
    """Report an observation separately from a bundled/related capability."""
    checks = {} if installed is None else installed
    notes = {} if capabilities is None else capabilities
    rows = []
    for tool in TOOLS:
        state = observed_state(checks, tool.id)
        readiness = ("READY" if state == "present" else "MANUAL" if tool.mode == "manual"
                     else "MISSING" if target in PUBLIC_TARGETS else "NOT_SUPPORTED")
        rows.append({**asdict(tool), "state": state, "readiness": readiness,
                     "installed": state == "present", "operational_pass": False,
                     "observation": checks.get(tool.id),
                     "related_capability": notes.get(tool.id, BUNDLED_RELATED.get(tool.id)),
                     "default_selected": tool.id in DEFAULT_SELECTION})
    return {"schema": "xce.toolchain.catalog/1", "target": target,
            "automatic_profile_supported": target in PUBLIC_TARGETS, "rows": rows}


def _offer_files(offer: Mapping[str, object] | None, target: str, route: str) -> tuple[dict, ...]:
    """Read display data from an existing backend plan; never echo its grant."""
    result = {}
    if not offer or not offer.get("plan"):
        return ()
    for row in offer.get("files", ()):
        if not isinstance(row, Mapping):
            raise ValueError("Malformed existing package offer")
        name, url, length, sha = (row.get(k) for k in ("file", "url", "bytes", "sha256"))
        if not (isinstance(name, str) and 0 < len(name) <= 255 and "/" not in name and "\\" not in name
                and isinstance(url, str) and type(length) is int and 0 < length <= 2_000_000_000
                and isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{64}", sha)):
            raise ValueError("Malformed existing package offer")
        address = urlsplit(url)
        if (address.scheme != "https" or address.username or address.password or address.port
                or address.query or address.fragment or not address.path.endswith("/" + name)):
            raise ValueError("Unexpected source in existing package offer")
        wheel = (route == "factory" and target in PUBLIC_TARGETS and address.hostname == "files.pythonhosted.org"
                 and address.path.startswith("/packages/") and name.endswith(".whl")
                 and name.split("-", 1)[0].replace("_", "-") in FACTORY_IDS)
        godot = (route == "factory" and target == "Windows-x64" and address.hostname == "github.com"
                 and address.path.startswith("/godotengine/godot-builds/releases/download/") and name.startswith("Godot_")
                 and name.endswith("_win64.exe.zip"))
        blender = ((route == "blender" or (route == "factory" and offer.get("blender_requested") is True))
                   and target == "Windows-x64" and address.hostname == "download.blender.org"
                   and address.path.startswith("/release/") and name.startswith("blender-") and name.endswith("-windows-x64.zip"))
        if not (wheel or godot or blender):
            raise ValueError("Unexpected source in existing package offer")
        val = {"file": name, "url": url, "bytes": length, "sha256": sha}
        if name in result and result[name] != val:
            raise ValueError("Conflicting pin in existing package offer")
        result[name] = val
    return tuple(result.values())


def plan(requested: Iterable[str] | None = None, target: str = "source",
         factory_descriptors: Mapping[str, object] | None = None, *,
         installed: Mapping[str, object] | None = None,
         blender_offer: Mapping[str, object] | None = None) -> dict:
    """Route selected tools to existing platform-reviewed setup, never to pip.

    The caller must supply exact, trusted backend descriptors. The returned
    data never authorizes a transfer. An opt-in Blender already in the Factory
    backend batch is the same authority; a separate offer is not.
    """
    checks = {} if installed is None else installed
    selection = normalize_selection(requested)
    ignored = ["makehuman"] if "mpfb2" in selection and "makehuman" in selection else []
    selected = [ident for ident in selection if ident not in ignored]
    pending = [ident for ident in selected if ident in BY_ID and BY_ID[ident].mode == "manual"
               and observed_state(checks, ident) != "present"]
    routes = []
    combined = bool(factory_descriptors and factory_descriptors.get("blender_requested") is True)
    wants_blender = "blender" in selected
    if combined and not wants_blender:
        raise ValueError("Factory batch includes Blender not named in the selection")
    if combined or ("opencv" in selected and observed_state(checks, "opencv") != "present"):
        files = _offer_files(factory_descriptors, target, "factory")
        routes.append({"id": "factory", "plan_action": "factory-plan", "install_action": "factory-install",
                       "plan_args": {"include_blender": combined},
                       "compatible": target in PUBLIC_TARGETS, "files": list(files),
                       "components": [*FACTORY_IDS, "godot"] + (["blender"] if combined else []),
                       "godot_manual": bool(factory_descriptors and factory_descriptors.get("godot_manual")),
                       "blender_manual": bool(combined and factory_descriptors.get("blender_manual"))})
    if wants_blender and not combined and observed_state(checks, "blender") != "present":
        files = _offer_files(blender_offer, target, "blender")
        routes.append({"id": "blender-authoring", "plan_action": "tools-status", "install_action": "tools-install",
                       "compatible": target == "Windows-x64", "files": list(files), "components": ["blender"]})
    return {"schema": "xce.toolchain.plan/1", "target": target, "requested": list(selection), "selected": selected,
            "ignored_alternatives": ignored, "manual_pending": pending, "routes": routes,
            "download_bytes": sum(f["bytes"] for r in routes for f in r["files"]),
            "single_existing_grant": sum(bool(route["files"]) for route in routes) <= 1,
            "no_download_started": True}
