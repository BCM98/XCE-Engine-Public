"""Orthographic tiled z-buffer renderer. All passes share geometry and camera."""

import os

import moderngl as gl
import numpy as np
from PIL import Image

from xce.platform42 import graphics_context, policy

from .surface_maps import validate as validate_surface_maps

VS = """#version 330
in vec3 p,n;
in vec2 uv;
in vec4 w,j;
layout(std140) uniform Palette { mat4 skin[256]; };
uniform vec2 yaw;
uniform vec4 tile;
uniform float span,aspect,centerY;
out vec2 tx;
out vec3 norm;
void main(){
 mat4 M=skin[int(j.x)]*w.x+skin[int(j.y)]*w.y+skin[int(j.z)]*w.z+skin[int(j.w)]*w.w;
 vec3 v=(M*vec4(p,1.)).xyz;
 mat3 R=mat3(yaw.x,0,-yaw.y,0,1,0,yaw.y,0,yaw.x);
 v=R*v;
 vec2 pos=vec2(v.x/aspect,v.y-centerY)*2./span;
 gl_Position=vec4((pos-tile.xy)*tile.zw,-v.z*.5,1.);
 norm=R*mat3(M)*n;
 tx=uv;
}"""
FS = """#version 330
uniform sampler2D paint,surfaceORM;
uniform bool useSurface;
uniform vec3 tint;
uniform float id,rough;
uniform int studio;
uniform float sheenPower;
in vec2 tx;
in vec3 norm;
layout(location=0) out vec4 rgba;
layout(location=1) out vec4 normalID;
void main(){
 vec3 N=normalize(norm);
 vec3 L=normalize(vec3(-.45,.67,.8));
 float shade=.84+.19*max(0.,dot(N,L));
 float rim=pow(1.-abs(N.z),3.);
 vec3 base=texture(paint,tx).rgb*tint;
 if(studio==0) {
   rgba=vec4(base*shade+rim*vec3(.047,.055,.078)+rough*pow(max(0.,dot(N,normalize(L+vec3(0,0,1)))),32.),1);
 } else {
   float key=max(0.,dot(N,L));
   float fill=max(0.,dot(N,normalize(vec3(.85,.22,.56))));
   float back=max(0.,dot(N,normalize(vec3(.30,.61,-.72))));
   float exponent=sheenPower,strength=rough,occ=1.;
   vec3 reflection=vec3(1.,.94,.85);
   if(useSurface){
     vec3 detail=texture(surfaceORM,tx).rgb;
     exponent=mix(72.,6.,detail.g);
     strength=rough*mix(1.35,.60,detail.g);
     occ=detail.r;
     reflection=mix(reflection,base,detail.b);
   }
   float spec=pow(max(0.,dot(N,normalize(L+vec3(0,0,1)))),exponent);
   float ambient=studio==1?.60:.48;
   float body=ambient*occ+(studio==1?.35:.44)*key+.14*fill;
   vec3 rimlight=vec3(.035,.048,.068)*rim*back;
   vec3 shaded=base*body+base*key*vec3(.053,.023,0.)+rimlight+spec*strength*reflection;
   rgba=vec4(shaded,1.);
 }
 normalID=vec4(.5*N+.5,id/255.);
}"""


NORMAL_VS = (
    VS.replace("in vec4 w,j;", "in vec4 w,j,tangent;")
    .replace("out vec3 norm;", "out vec3 norm;\nout vec4 frameTang;")
    .replace(" norm=R*mat3(M)*n;", " norm=R*mat3(M)*n;\n frameTang=vec4(R*mat3(M)*tangent.xyz,tangent.w);")
)
NORMAL_FS = (
    FS.replace("uniform bool useSurface;", "uniform bool useSurface,useNormal;\n"
               "uniform sampler2D surfaceNormal;\nuniform float normalStrength;\nin vec4 frameTang;")
    .replace(" vec3 N=normalize(norm);", """ vec3 N=normalize(norm);
 if(useNormal){
   vec3 T=normalize(frameTang.xyz-N*dot(N,frameTang.xyz));
   vec3 B=cross(N,T)*frameTang.w;
   vec3 d=texture(surfaceNormal,tx).rgb*2.-1.;
   N=normalize(T*d.x*normalStrength+B*d.y*normalStrength+N*max(.001,d.z));
 }""")
)


class View:
    def __init__(self, ch, size=None, aa=True):
        size = size or policy(os.getenv("XCE_PROFILE", "AUTO"))["tile"]
        if not 1 <= len(ch.joints) <= 256 or not 1 <= len(ch.meshes) <= 255:
            raise ValueError("exceeded skin palette or object ID range")
        for part in ch.meshes:
            ids = part["joints"]
            weights = part["weights"]
            if (
                ids.shape != (len(part["position"]), 4)
                or weights.shape != ids.shape
                or not np.issubdtype(ids.dtype, np.integer)
                or np.any(ids < 0)
                or np.any(ids >= len(ch.joints))
                or np.any(weights < 0)
                or not np.allclose(weights.sum(axis=1), 1, atol=1e-5, rtol=0)
            ):
                raise ValueError("invalid skin influences")
        self.ch = ch
        self.look = {"legacy": 0, "studio-soft": 1, "studio-contrast": 2}[
            getattr(ch, "look", "legacy")
        ]
        self.size = size
        c = self.ctx = graphics_context(gl)
        self.aa_samples = 0
        self.preview = None
        self.resolved = None
        self.normal_mode = any(m.get("normal_tex") is not None and m.get("tangent") is not None for m in ch.meshes)
        self.shader = program = c.program(vertex_shader=NORMAL_VS if self.normal_mode else VS,
                                          fragment_shader=NORMAL_FS if self.normal_mode else FS)
        # OpenGL 3.3 guarantees at least 16 KiB per uniform block.
        block = program["Palette"]
        block.binding = 0
        self.palette = c.buffer(reserve=block.size)
        self.parts = []
        program["surfaceORM"].value = 1
        if self.normal_mode:
            program["surfaceNormal"].value = 2
        for m in ch.meshes:
            orm, tangent, strength = validate_surface_maps(m)
            columns = [m[k] for k in ("position", "normal", "uv", "weights", "joints")]
            fmt = "3f 3f 2f 4f 4f"; names = ("p", "n", "uv", "w", "j")
            if self.normal_mode:
                columns.append(tangent if tangent is not None else np.zeros((len(m["position"]),4),np.float32))
                fmt += " 4f"; names += ("tangent",)
            v = c.buffer(np.float32(np.hstack(columns)).tobytes())
            tri = c.buffer(m["triangles"].tobytes())
            obj = c.vertex_array(program, [(v, fmt, *names)], tri)
            color = m["texture"] if m["texture"] is not None else np.full((2, 2, 3), 255, np.uint8)
            tex = c.texture((color.shape[1], color.shape[0]), 3, color.tobytes())
            tex.repeat_x = False
            tex.repeat_y = False
            tex.build_mipmaps()
            if self.look and hasattr(tex, "anisotropy"):
                tex.anisotropy = min(4, c.max_anisotropy)
            surface = None
            if orm is not None:
                surface = c.texture((orm.shape[1],orm.shape[0]),3,orm.tobytes())
                surface.repeat_x = surface.repeat_y = False
                surface.build_mipmaps()
            detail = None
            normal = m.get("normal_tex")
            if tangent is not None and normal is not None:
                detail = c.texture((normal.shape[1],normal.shape[0]),3,normal.tobytes())
                detail.repeat_x = detail.repeat_y = False
                detail.build_mipmaps()
            self.parts.append((obj, tex, surface, detail, strength, m))
        dim = (size, size)
        self.fb = c.framebuffer([c.texture(dim, 4), c.texture(dim, 4)], c.depth_texture(dim))
        if aa and self.look:
            samples = min(c.max_samples, 4)
            if samples >= 2:
                try:
                    self.preview = c.framebuffer(
                        [c.renderbuffer(dim, 4, samples=samples)],
                        c.depth_renderbuffer(dim, samples=samples),
                    )
                    self.resolved = c.framebuffer([c.texture(dim, 4)], c.depth_renderbuffer(dim))
                    self.aa_samples = samples
                except (gl.Error, ValueError):
                    # Some drivers report samples but reject a particular attachment format.
                    self.preview = self.resolved = None
        c.enable(gl.DEPTH_TEST)

    def shot(
        self, width, height, degrees=0, clip=None, frame=0, passes=False, portrait=False, hide=()
    ):
        if min(width, height) < 32 or max(width, height) > 8192:
            raise ValueError("invalid dimensions")
        count = 3 if passes else 1
        imgs = [Image.new("RGBA", (width, height)) for _ in range(min(count, 2))]
        if passes:
            imgs.append(Image.new("I;16", (width, height)))
        p = self.shader
        angle = np.deg2rad(degrees)
        p["yaw"].value = (np.cos(angle), np.sin(angle))
        p["aspect"].value = width / height
        p["centerY"].value = (0.896 if portrait else 0.5) * self.ch.height
        p["span"].value = (0.244 if portrait else 1.115) * self.ch.height
        poses = self.ch.matrices(clip, frame)
        if poses.shape != (len(self.ch.joints), 4, 4) or not np.isfinite(poses).all():
            raise ValueError("invalid pose")
        self.palette.write(np.float32(poses.transpose(0, 2, 1)).tobytes())
        self.palette.bind_to_uniform_block(0)
        extra_samples = self.aa_samples if not passes else 0
        target = self.preview if extra_samples else self.fb
        target.use()
        p["studio"].value = self.look
        size = self.size
        for top in range(0, height, size):
            for left in range(0, width, size):
                if extra_samples:
                    target.use()
                target.clear()
                p["tile"].value = (
                    (left * 2 + size) / width - 1,
                    1 - (top * 2 + size) / height,
                    width / size,
                    height / size,
                )
                for i, (obj, tex, surface, detail, strength, m) in enumerate(self.parts, 1):
                    if m["material"] in hide:
                        continue
                    tex.use(0)
                    p["useSurface"].value = surface is not None
                    if surface is not None:
                        surface.use(1)
                    if self.normal_mode:
                        p["useNormal"].value = detail is not None
                        if detail is not None:
                            detail.use(2)
                            p["normalStrength"].value = .17 if strength is None else strength
                    p["tint"].value = tuple(m["rgb"])
                    specular, gloss = {
                        "gold": (0.16, 34.0),
                        "silk": (0.075, 21.0),
                        "skin": (0.041, 25.0),
                        "hair": (0.088, 33.0),
                        "fur": (0.028, 19.0),
                    }.get(m["material"], (0.025, 25.0))
                    p["rough"].value = (
                        specular if self.look else (0.22 if m["material"] == "gold" else 0.015)
                    )
                    p["sheenPower"].value = gloss
                    p["id"].value = i
                    obj.render()
                if extra_samples:
                    self.ctx.copy_framebuffer(self.resolved, target)
                    # Multisample alpha resolve averages against zero (premultiplied).
                    # Export straight-alpha PNG to avoid dark rims in other compositors.
                    raw = self.resolved.read(components=4)
                    block = Image.frombytes("RGBa", (size, size), raw, "raw", "RGBa", 0, -1)
                    imgs[0].paste(block.convert("RGBA"), (left, top))
                    continue
                for i, img in enumerate(imgs):
                    if i < 2:
                        raw = self.fb.read(attachment=i, components=4)
                        block = Image.frombytes("RGBA", (size, size), raw, "raw", "RGBA", 0, -1)
                    else:
                        raw = self.fb.read(attachment=-1, components=1, dtype="f4")
                        block = Image.fromarray(
                            np.uint16(np.frombuffer(raw, "f4").reshape(size, size)[::-1] * 65535)
                        )
                    img.paste(block, (left, top))
        if not passes:
            return imgs[0]
        return imgs[0], imgs[1].convert("RGB"), imgs[1].getchannel("A"), imgs[2]

    def close(self):
        self.ctx.release()
