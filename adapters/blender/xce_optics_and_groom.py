"""Opt-in Blender 4.3 art pass for the original XCE Real Human geometry.

Nothing is read from external galleries or sent outside Blender. The caller
imports the known XCE GLB first. Additional materials/meshes are Blender art;
we deliberately do not assert that cornea refraction survives GLB export.
"""
from collections import Counter
from math import cos, pi, sin, sqrt
from random import Random

import bpy
from mathutils import Vector


def _find(stem):
    matches = [o for o in bpy.context.scene.objects
               if o.type == "MESH" and o.name.split(".", 1)[0] == stem]
    if len(matches) != 1:
        raise ValueError("Expected exactly one XCE mesh: " + stem)
    return matches[0]


def _world(o):
    return [o.matrix_world @ v.co for v in o.data.vertices]


def _box(o):
    vs = _world(o)
    lo = Vector([min(v[i] for v in vs) for i in range(3)])
    hi = Vector([max(v[i] for v in vs) for i in range(3)])
    return (lo + hi) * .5, (hi - lo) * .5


def _bsdf(m):
    if not m or not m.use_nodes:
        return None
    return next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def _set(node, **values):
    for name, value in values.items():
        if name in node.inputs:
            node.inputs[name].default_value = value


def _material(name, color, **values):
    m = bpy.data.materials.new("XCE Art | " + name)
    m.diffuse_color = (*color, 1)
    m.use_nodes = True
    n = _bsdf(m)
    _set(n, **{"Base Color": (*color, 1), **values})
    return m, n


def _tint(mat, shader, factor=None, socket=None):
    mix=mat.node_tree.nodes.new("ShaderNodeMixRGB")
    mix.label="Art tint on original XCE color pixels"
    mix.blend_type="MULTIPLY"
    mix.inputs[0].default_value=1
    base=shader.inputs["Base Color"]
    if base.is_linked:
        mat.node_tree.links.new(base.links[0].from_socket,mix.inputs[1])
    else:
        mix.inputs[1].default_value=base.default_value
    if socket is not None:
        mat.node_tree.links.new(socket,mix.inputs[2])
    else:
        mix.inputs[2].default_value=(*factor,1)
    mat.node_tree.links.new(mix.outputs["Color"],base)


def _skin(face, center, eye_span):
    existing = list(face.data.materials)
    if not existing or not _bsdf(existing[0]):
        raise ValueError("XCE face is missing its original Principled texture material")
    # A copy preserves the source image, UVs, baked tangent normal map and other users.
    mat = existing[0].copy()
    mat.name = "XCE Art | Skin, regional roughness"
    face.data.materials[0] = mat
    n = _bsdf(mat)
    _set(n, **{"Subsurface Weight": .11, "Subsurface Radius": (1., .46, .29),
               "Subsurface Scale": .00130, "Specular IOR Level": .30, "IOR": 1.42})
    attr = face.data.color_attributes.new(name="XCE_SkinRoughness", type="FLOAT_COLOR", domain="POINT")
    values, roughness, colors = [], [], []
    s = eye_span / .062
    for v in _world(face):
        x, y, z = (v - center) / s
        f = max(0., min(1., (.022 - y) / .030))
        nose = _gauss(x / .012, (z + .010) / .025) * f
        brow = _gauss(x / .031, (z - .030) / .022) * f
        cheeks = _gauss((abs(x) - .035) / .018, (z + .020) / .025) * f
        r = min(.56, max(.32, .495 - .160*nose - .045*brow + .038*cheeks))
        roughness.append(r)
        values.extend((r, r, r, 1.))
        flush=max(nose*.35,cheeks*.82)
        colors.extend((.89-.033*flush,.79-.074*flush,.72-.084*flush,1))
    attr.data.foreach_set("color", values)
    vn = mat.node_tree.nodes.new("ShaderNodeVertexColor")
    vn.layer_name = attr.name
    vn.label = "Procedural per-vertex model regions, no replacement photo"
    mat.node_tree.links.new(vn.outputs["Color"], n.inputs["Roughness"])
    color=face.data.color_attributes.new(name="XCE_SkinTint",type="FLOAT_COLOR",domain="POINT")
    color.data.foreach_set("color", colors)
    cn=mat.node_tree.nodes.new("ShaderNodeVertexColor")
    cn.layer_name=color.name
    _tint(mat,n,socket=cn.outputs["Color"])
    return dict(min=round(min(roughness), 4), max=round(max(roughness), 4),
                vertices=len(roughness), sss_weight=.11, sss_scale_mm=1.30, original_albedo="unchanged source pixels; node tint applied")


def _gauss(a, b):
    from math import exp
    return exp(-a*a - b*b)


def _bound_mesh(name, source, world_verts, faces, mats):
    xform = source.matrix_world.copy()
    inv = xform.inverted()
    data = bpy.data.meshes.new(name)
    data.from_pydata([inv @ Vector(v) for v in world_verts], [], faces)
    data.update()
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = source.parent
    obj.matrix_world = xform
    for mat in mats:
        data.materials.append(mat)
    for f in data.polygons:
        f.use_smooth = True
    # XCE's ocular and scalp are head-bound. Preserve that binding in the review scene.
    arm = next((m for m in source.modifiers if m.type == "ARMATURE" and m.object is not None), None)
    if arm and arm.object.data.bones.get("Head"):
        vgroup = obj.vertex_groups.new(name="Head")
        vgroup.add(list(range(len(world_verts))), 1, "REPLACE")
        modifier = obj.modifiers.new("Existing XCE head rig", "ARMATURE")
        modifier.object = arm.object
    return obj


def _radial_annulus(c, radius, rings, y_at, steps=64):
    verts, faces, radial = [], [], []
    for r in rings:
        for j in range(steps):
            a = 2*pi*j/steps
            verts.append((c.x+radius*r*cos(a), y_at(r), c.z+radius*r*sin(a)))
            radial.append((r, a))
    for i in range(len(rings)-1):
        for j in range(steps):
            a=i*steps+j
            b=i*steps+(j+1)%steps
            # Screen X/Z winding, toward the anatomical anterior (-Y).
            faces.append((a, a+steps, b+steps, b))
    return verts, faces, radial


def _fill_center(c, vertices, faces, *, y, steps=64, reverse=False):
    center = len(vertices)
    vertices.append((c.x, y, c.z))
    for j in range(steps):
        face = (center, j, (j+1)%steps)
        faces.append(face[::-1] if reverse else face)


def _optics(eye, use_transmission):
    c, r = _box(eye)
    front = c.y-r.y
    iris_r = min(r.x, r.z)*.46
    if not .006 <= min(r) <= .025 or not .003 <= iris_r <= .010:
        raise ValueError(f"Unexpected XCE eye dimensions: {eye.name}: {tuple(r)}")
    if not use_transmission:
        # EEVEE/preview retains the original room-lit opaque eye without a fake transparent shell.
        return {"eye":eye.name, "status":"ORIGINAL_EYE_NON_CYCLES", "iris_diameter_mm":round(2000*iris_r,2)}
    ratio=min(r.x, r.z)/.012
    iris_rim = front + .00077*ratio
    iris_y = lambda rho: iris_rim + .00054*ratio*(1-rho*rho)
    orig = eye.data.materials[0]
    if not _bsdf(orig):
        raise ValueError("Expected original procedural ocular material")
    mat = orig.copy(); mat.name="XCE Art | native sclera"
    _set(_bsdf(mat), **{"Roughness": .31, "IOR": 1.37, "Specular IOR Level": .30})
    eye.data.materials[0] = mat

    # Recess the original globe only in the narrow front iris region in this
    # Blender copy. The original geometry/master on disk is untouched.
    from_inv=eye.matrix_world.inverted()
    pushed=0
    for v in eye.data.vertices:
        p=eye.matrix_world @ v.co
        rho=sqrt((p.x-c.x)**2+(p.z-c.z)**2)/iris_r
        if p.y>=c.y or rho>=1.04:
            continue
        u=min(1.,max(0.,(1.04-rho)/.21))
        p.y+= .00196*ratio*u*u*(3-2*u)
        v.co=from_inv @ p
        pushed+=1
    eye.data.update()

    pigment, pigment_bsdf = _material("Chestnut iris", (.05,.021,.010), Roughness=.37, IOR=1.39)
    pupil, _ = _material("Recessed pupil", (.002,.0016,.0014), Roughness=.62)
    vert, faces, samples = _radial_annulus(c,iris_r,[.34,.39,.47,.60,.75,.88,.95,1.0],iris_y)
    ring_faces=len(faces)
    pupil_y=iris_y(.34)+.00021*ratio
    _fill_center(c,vert,faces,y=pupil_y)
    iris=_bound_mesh("XCE Art Iris "+eye.name,eye,vert,faces,[pigment,pupil])
    for f in list(iris.data.polygons)[ring_faces:]:
        f.material_index=1
    attr=iris.data.color_attributes.new(name="XCE_IrisPigment",type="FLOAT_COLOR",domain="POINT")
    colors=[]
    for rho,a in samples:
        fib=.5+.5*sin(37*a+2.0*sin(6*a)+12*rho)
        fine=.5+.5*cos(61*a-7*rho)
        shade=(.76+.34*fib+.19*fine)*(1.-.70*max(0.,(rho-.81)/.19))
        corona=.013*(1.-min(1.,max(0.,(rho-.35)/.25)))
        colors.extend((.096*shade+corona,.042*shade+.40*corona,.019*shade+.18*corona,1.))
    colors.extend((.002,.0016,.0014,1.))
    attr.data.foreach_set("color", colors)
    col=pigment.node_tree.nodes.new("ShaderNodeVertexColor"); col.layer_name=attr.name
    pigment.node_tree.links.new(col.outputs["Color"],pigment_bsdf.inputs["Base Color"])
    shell_r=min(r.x,r.z)*.56
    cornea_y=lambda rho:front+ratio*(-.00048+.00241*(rho**2))
    inner=lambda rho:cornea_y(rho)+.00022*ratio
    rings=[.09,.18,.28,.39,.50,.61,.72,.83,.91,1.]
    outer_v, outer_f, _=_radial_annulus(c,shell_r,rings,cornea_y)
    _fill_center(c,outer_v,outer_f,y=cornea_y(0))
    inner_v, inner_f, _=_radial_annulus(c,shell_r,rings,inner)
    _fill_center(c,inner_v,inner_f,y=inner(0))
    n=len(outer_v)
    faces2=outer_f+[tuple(n+i for i in f[::-1]) for f in inner_f]
    edge=(len(rings)-1)*64
    for j in range(64):
        a=edge+j; b=edge+(j+1)%64
        faces2.append((a,a+n,b+n,b))
    clear,_=_material("Clear cornea",(.995,.995,.995),**{
        "Roughness":.058,"IOR":1.376,"Transmission Weight":1.,
        "Specular IOR Level":.5,"Coat Weight":.05})
    shell=_bound_mesh("XCE Art Cornea "+eye.name,eye,outer_v+inner_v,faces2,[clear])
    return dict(eye=eye.name, original_globe_vertices_adjusted=pushed, iris_vertices=len(iris.data.vertices),
                cornea_vertices=len(shell.data.vertices), iris_diameter_mm=round(2000*iris_r,2),
                iris_rim_to_pupil_mm=round(1000*(pupil_y-iris_rim),2),
                cornea_apex_to_pupil_mm=round(1000*(pupil_y-cornea_y(0)),2),
                shell_thickness_mm=round(.22*ratio,3), cornea_ior=1.376)


def _hair_finish():
    shared={}
    assigned=0
    for o in bpy.context.scene.objects:
        if o.type!="MESH" or not o.name.startswith(("Scalp_Swept","Chignon","Tress","Temple")):
            continue
        for i,m in enumerate(o.data.materials):
            if not _bsdf(m):
                continue
            if m.name not in shared:
                c=m.copy();c.name="XCE Art | dark hair "+m.name
                n=_bsdf(c)
                _set(n, **{"Roughness":.48,"Metallic":0.,"Specular IOR Level":.18,
                           "Anisotropic IOR Level":.25,"Coat Weight":.04,"Coat Roughness":.34})
                _tint(c,n,(.53,.42,.36))
                shared[m.name]=c
            o.data.materials[i]=shared[m.name]
            assigned+=1
    return {"mesh_material_slots":assigned,"shader_copies":len(shared),"original_image_maps_retained":True}


def _brows(face, eyes, span):
    from mathutils.bvhtree import BVHTree
    vertices=_world(face)
    mesh=BVHTree.FromPolygons(vertices,[list(p.vertices) for p in face.data.polygons])
    rng=Random(1186)
    mat,_=_material("Fine brow hairs",(.046,.028,.020), Roughness=.65)
    scale=span/.062
    mid=sum(p.x for p in eyes)*.5
    v=[]; f=[]; count=0
    for center in eyes:
        side=1 if center.x>mid else -1
        for j in range(48):
            t=j/47
            axis=(.032*(t-.43)+.0010*(rng.random()-.5))*scale*side
            z=center.z+(.0128+.0049*sin(pi*t*.89)-.0020*t+.00155*(rng.random()-.5))*scale
            x=center.x+axis
            bend=side*(.0013+.0023*t)*scale
            height=(.0022-.0013*t)*scale
            offsets=[(x+bend*u, z+height*u) for u in (0.,.35,.72,1.)]
            rows=[]
            for xx,zz in offsets:
                hit,_,_,_=mesh.ray_cast(Vector((xx,center.y-.09,zz)),Vector((0,1,0)),.155)
                if hit is None:
                    break
                rows.append(hit)
            if len(rows)!=4:
                continue
            idx=len(v);count+=1
            for k,point in enumerate(rows):
                width=.000077*scale*(1-.90*k/3)
                v.extend((point+Vector((-width,-.00022*scale,0)),point+Vector((width,-.00022*scale,0))))
            f.extend((idx+k,idx+k+1,idx+k+3,idx+k+2) for k in (0,2,4))
    if count:
        _bound_mesh("XCE Art Procedural eyebrows",face,v,f,[mat])
    return count


def _line_groom(scalp, center, eye_span):
    s=eye_span/.062
    vs=_world(scalp)
    def key(v):
        return tuple(round(float(x),5) for x in v)
    edges=Counter()
    representative={}
    for poly in scalp.data.polygons:
        inds=poly.vertices
        for j,a in enumerate(inds):
            b=inds[(j+1)%len(inds)]
            pa,pb=vs[a],vs[b]
            k=tuple(sorted((key(pa),key(pb))))
            if k[0]==k[1]:
                continue
            edges[k]+=1; representative[k]=(pa,pb)
    edge=[]
    for k,n in edges.items():
        if n!=1:
            continue
        a,b=representative[k]
        p=(a+b)*.5
        if abs(p.x-center.x)>.079*s or p.z-center.z<.032*s or p.z-center.z>.106*s or p.y-center.y>.020*s:
            continue
        if (b-a).length<.0003*s:
            continue
        edge.append((a,b))
    if len(edge)<5:
        raise ValueError("The fitted XCE scalp did not provide a valid frontal hairline")
    random=Random(858)
    slots=[]
    for a,b in edge:
        n=max(1,round((b-a).length/(.00082*s)))
        slots.extend(a.lerp(b,(j+.15+.63*random.random())/n) for j in range(n))
    if len(slots)>230:
        slots=random.sample(slots,230)
    strand,_=_material("Soft baby hair",(.039,.028,.024),**{"Roughness":.42,"Anisotropic IOR Level":.22})
    vv=[]; ff=[]; sides=5; rings=7
    for p in slots:
        # The first ring embeds just under the existing cap. Short filaments
        # sweep over the scalp, not as long flyaways across the face.
        length=s*random.uniform(.0038,.012)
        radius=s*random.uniform(.000034,.000072)
        fan=(-.6 if p.x<center.x else .37)+random.uniform(-.23,.24)
        start=len(vv)
        for u in range(rings):
            t=u/(rings-1)
            point=p+Vector((fan*length*t, s*(.00032+.0025*t)-sin(pi*t)*.00068*s,
                            length*t))
            for k in range(sides):
                a=2*pi*k/sides
                rr=radius*(1-.93*t)**.8
                vv.append(point+Vector((rr*cos(a),rr*sin(a),0)))
        for u in range(rings-1):
            for k in range(sides):
                a=start+u*sides+k
                b=start+u*sides+(k+1)%sides
                ff.append((a,b,b+sides,a+sides))
    groom=_bound_mesh("XCE Art Frontal micro groom",scalp,vv,ff,[strand])
    return {"source_boundary_segments":len(edge),"rooted_strands":len(slots),
            "groom_vertices":len(groom.data.vertices),"max_length_mm":round(12*s,2)}


def apply():
    """Apply once to an imported native XCE scene. Return measurements, not ratings."""
    if any(o.name.startswith("XCE Art ") for o in bpy.context.scene.objects):
        raise ValueError("The optional art preset is already present in this scene")
    face=_find("Face"); scalp=_find("Scalp_Swept"); ocular=[_find("Ocular"+s) for s in ("L","R")]
    centers=[_box(o)[0] for o in ocular]; mid=(centers[0]+centers[1])*.5
    span=(centers[0]-centers[1]).length
    if not .035<=span<=.084:
        raise ValueError("Unexpected interocular spacing")
    return {"schema":"xce.blender-optics-groom/1","native_blender":bpy.app.version_string,
            "source_scope":"generated XCE adult fictional head; original procedural colors and existing licensed geometry",
            "eyes":[_optics(o,bpy.context.scene.render.engine=="CYCLES") for o in ocular],
            "skin":_skin(face,mid,span), "hair_finish":_hair_finish(),
            "brows":{"rooted_strands":_brows(face,centers,span)},"groom":_line_groom(scalp,mid,span),
            "eye_center_separation_mm":round(span*1000,3),"gltf_export":"NOT_RUN_BLENDER_ONLY"}


def _aim_portrait(obj,p):
    obj.rotation_euler=(Vector(p)-obj.location).to_track_quat("-Z","Y").to_euler()


def setup_portrait():
    """Set the reusable, fixed neutral look without rendering or file changes."""
    eyes = [_box(_find("Ocular"+side))[0] for side in ("L","R")]
    pose = (eyes[0] + eyes[1]) * .5
    samples = 28
    scene=bpy.context.scene
    scene.render.engine="CYCLES"
    scene.cycles.device="CPU"
    scene.cycles.samples=samples
    scene.cycles.use_denoising=False  # This Blender build has no OpenImageDenoise.
    scene.cycles.max_bounces=8
    scene.cycles.transmission_bounces=6
    scene.cycles.sample_clamp_indirect=2
    scene.cycles.caustics_refractive=False
    scene.cycles.caustics_reflective=False
    scene.render.resolution_x=640;scene.render.resolution_y=780
    scene.render.resolution_percentage=100
    scene.render.threads_mode="FIXED";scene.render.threads=4
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGB"
    scene.view_settings.view_transform="AgX"
    scene.view_settings.exposure=-.52
    world=bpy.data.worlds.new("Neutral studio world")
    world.use_nodes=True
    bg=world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value=(.36,.392,.445,1)
    bg.inputs["Strength"].default_value=.24
    scene.world=world
    center=Vector(pose)
    def panel(name,ofs,energy,sz,color):
        data=bpy.data.lights.new(name,"AREA")
        data.energy=energy;data.shape="DISK";data.size=sz;data.color=color
        obj=bpy.data.objects.new(name,data);scene.collection.objects.link(obj)
        obj.location=center+Vector(ofs);_aim_portrait(obj,center)
    panel("Neutral key",(-.53,-.58,.44),42,.46,(1.,.965,.93))
    panel("Neutral fill",(.46,-.44,.11),17,.42,(.92,.96,1.))
    panel("Neutral rim",(.31,.25,.39),39,.37,(1.,.98,.955))
    data=bpy.data.cameras.new("Fixed portrait lens")
    data.type="PERSP";data.lens=73;data.clip_start=.03
    cam=bpy.data.objects.new("Fixed portrait camera",data)
    scene.collection.objects.link(cam);scene.camera=cam
    cam.location=center+Vector((.078,-.75,.048))
    _aim_portrait(cam,center+Vector((0,0,-.018)))
    return scene
