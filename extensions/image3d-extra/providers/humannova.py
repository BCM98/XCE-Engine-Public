"""HumanNOVA upstream compatibility card. No network, installs or execution."""
REV = "0ebb45df61f5a12801af31e2de2a3b75a2aa835a"
REPO = "https://github.com/HumanNOVA/HumanNOVA"
WHY = ("The pinned run.py accepts --model-save-format but never reads it, never "
       "calls HumanNOVA.extract_mesh, and only writes the input preview and, with "
       "--render, rendered frames/movie. No root source license or redistribution "
       "grant was found. The separately supplied checkpoints and SMPL asset also "
       "need individual clearance. XCE refuses to label a preview or pose mesh as "
       "a reconstructed mesh.")


def spec():
    return {
        "id": "humannova", "label": "HumanNOVA", "repo_url": REPO, "commit": REV,
        "source": {"url": "https://codeload.github.com/HumanNOVA/HumanNOVA/zip/"+REV,
                   "sha256": "1afa358eee025319253be258556237be92694d610d846b9a0939d56efc60a093",
                   "bytes": 2181791, "allow_download": False,
                   "reason": "No license found in pinned source tree; metadata only."},
        "license": {"code": "NOASSERTION; no top-level LICENSE", "redistribution": False,
                    "source": REPO+"/tree/"+REV, "commercial": "Not established"},
        "weights": [
            {"name": "HumanNOVA essentials", "url": "https://drive.google.com/file/d/1rGUTBTddfzlhky2hZq8vER7e6m-ahUjo/view",
             "license": "NOASSERTION; bundled third-party components",
             "approval": "manual provider permissions required", "how": "No XCE download; upstream extract_essentials.sh documents origin."},
            {"name": "SMPL neutral via SMPLify archive",
             "url": "https://download.is.tue.mpg.de/download.php?domain=smplify&resume=1&sfile=mpips_smplify_public_v2.zip",
             "license": "Separate owner terms; not covered by a code or publication license",
             "approval": "per-user rights from model owner", "how": "Obtain separately; do not package."},
        ],
        "gpu": {"required": True, "runtime": "CUDA 12.1; PyTorch 2.4.1; Python 3.10",
                "vram_gb": None, "note": "run.py explicitly calls .cuda() despite its CPU fallback message."},
        "mode": "image-to-3d", "ready": False, "status": "BLOCKED_UPSTREAM_NO_MESH_AND_LICENSE",
        "reason": WHY, "outputs": [], "model_files": ["checkpoint/config_humannova.yaml",
          "checkpoint/ckpt_best.pth.tar", "checkpoint/SMPL_NEUTRAL.pkl"],
        "evidence": {"official_entry": ["run_preprocess.py", "hmr/hmr2.py", "run.py"],
                     "render_only": ["input.png", "render_000.png", "render.mp4"],
                     "unwired_api": "visualenc/base/system.py:HumanNOVA.extract_mesh",
                     "auto_install": False, "auto_download_weights": False,
                     "gpu_inference_tested": False},
    }


def command(job):
    raise ValueError(WHY)
