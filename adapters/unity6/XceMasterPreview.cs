// Unity 6 URP, com.unity.cloud.gltfast 6.x. For owner-verified local study GLBs only.
using System;
using System.IO;
using System.Security.Cryptography;
using GLTFast;
using UnityEngine;

public sealed class XceMasterPreview : MonoBehaviour {
    public string FileName = "master.glb";
    public string ExpectedSha256;
    public string Clip = "Idle";
    public int ExpectedBones = 20;
    private GltfImport model;
    private GameObject instance;

    private async void Start() {
        try {
            if (Path.GetFileName(FileName) != FileName || !FileName.EndsWith(".glb", StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Local GLB basename required");
            string path = Path.Combine(Application.streamingAssetsPath, FileName);
            byte[] data = File.ReadAllBytes(path);
            using (var hash = SHA256.Create()) {
                string hex = BitConverter.ToString(hash.ComputeHash(data)).Replace("-", "");
                if (!String.Equals(hex, ExpectedSha256, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("GLB digest mismatch");
            }
            model = new GltfImport();
            var settings = new ImportSettings { AnimationMethod = AnimationMethod.Legacy };
            if (!await model.LoadGltfBinary(data, new Uri(path), settings)) throw new InvalidDataException("GLB import failed");
            if (this == null) return;
            instance = new GameObject("XCE Study");
            instance.transform.SetParent(transform, false);
            if (!await model.InstantiateMainSceneAsync(instance.transform)) throw new InvalidDataException("Scene failed");
            if (this == null) return;
            var renderers = instance.GetComponentsInChildren<SkinnedMeshRenderer>();
            if (renderers.Length == 0) throw new InvalidDataException("Missing skinned geometry");
            foreach (var part in renderers)
                if (part.bones.Length != ExpectedBones || !part.sharedMesh || !part.sharedMaterial || !part.sharedMaterial.shader.isSupported)
                    throw new InvalidDataException("Check rig, material or URP shader variants");
            var player = instance.GetComponentInChildren<Animation>();
            if (!player || !player.Play(Clip)) throw new InvalidDataException("Missing animation");
            Debug.Log($"XCE ART_REVIEW_REQUIRED · {renderers.Length} meshes · {Clip}");
        } catch (Exception error) {
            if (instance) Destroy(instance);
            Debug.LogException(error);
        }
    }
    private void OnDestroy() { model?.Dispose(); }
}
