"""Local capability map for the pinned Humanoit editor and a one-way XCE handoff.

Planning does not start either application. Only two exported GLB contracts are
accepted here. No package fetch, auth, telemetry, retargeting or publication.
"""
from __future__ import annotations
from copy import deepcopy
import json
from pathlib import Path
import struct

COMMIT = "7c9c8984a696cb7cc65d9bc0a5bf421b79cc6da4"
REPO = "https://github.com/azakhary/humanoit"
SRC = REPO + "/blob/" + COMMIT + "/"
_ROUTE_INDEX = {}


def _register(id, state, source, target, gets, does_not, steps, evidence):
    _ROUTE_INDEX[id] = dict(id=id, status=state, source=source, destination=target,
                           artifact=gets, exclusions=does_not, steps=steps,
                           evidence=[SRC+p for p in evidence])


_register('petite-sculpt','upstream-authoring-requires-assets','Humanoit Petite package','Humanoit project',
          'Editable Petite body targets, face sculpt and local pose',
          ['No GNM coefficient transfer','Local assets must be licensed and complete'],
          ['Prepare the authorized CharacterRuntime, Materials and Library for the local editor.',
           'New Project → Petite; edit Body → Params and Face → Sculpt. Save As .humanoit.'],
          ['docs/editor.md','docs/packages.md','LICENSES.md'])
_register('strand-groom','upstream-authoring-requires-assets','Humanoit groom','Humanoit project / .hair',
          'Editable strand curves in Humanoit (exported GLB is a baked representation when included)',
          ['No registered scalp correspondence for GNM','Portrait SAFE-Hair has separate research restrictions'],
          ['Hair → Hairstyle; edit strands/locks, check roots against the current scalp.',
           'Keep the .humanoit project or save editable .hair. Confirm which hair is included on GLB export.'],
          ['docs/hair.md','src/hair-studio/export-terms.js','src/app/export.js'])
_register('pattern-garment','upstream-authoring-requires-assets','Humanoit patterns + authorized Petite','Humanoit fitted wardrobe',
          'Native 2D patterns, panels, sewing and the committed drape on its own character',
          ['GLB does not retain pattern editor/solver','No automatic GNM re-fit or skin weighting'],
          ['Clothing → Library, add garment, select it in Outfit and open Pattern.',
           'Optional native cloth simulation needs supported Companion/hardware. Inspect fit before exporting.'],
          ['docs/editor.md','src/clothing/export.js','docs/companion.md'])
_register('editable-project','keep-in-source-editor','Humanoit','Humanoit',
          '.humanoit local editable project; referenced packages may also be needed',
          ['Not a complete standalone neutral interchange mesh','Do not treat project, DNA or vendor ZIP as a GNM recipe'],
          ['Save As before building a rig. Preserve private package/asset permissions.',
           'Separately export a GLB to review geometry/skin in XCE.'],
          ['src/platform/project-file.js','docs/editor.md','src/app/export.js'])
_register('posed-glb','local-artifact-handoff','Humanoit → Export → Rigged model','XCE portable GLB / review',
          'Authorized self-contained binary glTF 2.0, source posed bind and exported visible wardrobe',
          ['No native sculpt history/guides','No live cloth simulation','No automatic GNM import'],
          ['Retain the .humanoit file locally; review terms for all assets.',
           'Export Rigged model on the chosen pose. Inspect the export report for omitted garments.',
           'Run the XCE handoff on that GLB, then validate pose, seams and materials visually.'],
          ['src/studio/rig-export.js','src/app/export.js','docs/editor.md','src/epic/export-terms.js'])
_register('animation-glb','local-artifact-handoff','Humanoit → Pose → Rigging','XCE portable GLB / review',
          'Authorized self-contained rigged glTF with at least one actual animation channel',
          ['No live garment simulation','No GNM bone-name or axis equivalence','A static rig is not a motion test'],
          ['Build rig; choose Portable · 4 weights for standard Three.js if appropriate.',
           'In GLB motion select the clip and frame range, then export animation rig.',
           'Use XCE to inspect actual mesh, skin and clips. Check playback in the target engine.'],
          ['src/studio/rig-export.js','src/app/export.js','docs/editor.md'])
_register('anime-viewport','preview-only','Humanoit Anime renderer','Viewport image',
          'A local PNG captures the illustrated head, hair volumes, lights and current camera',
          ['Does not export the illustrated mesh as seen','PNG cannot substitute for XCE GLB proof'],
          ['Export Viewport image if exact toon appearance is required.',
           'Compare separately with GLB; mesh export uses underlying native character.'],
          ['docs/reference-fit.md','docs/editor.md'])
_register('measurements','reference-only','Humanoit','Local CSV',
          'Measurement targets, fitted values and slider bounds, not geometry',
          ['Different landmarks/units and solvers require calibration before transfer'],
          ['Use Export → Measurements as a visual or numeric reference only.'],
          ['src/app/export.js','docs/editor.md'])
_register('surface-obj','reference-only','Humanoit','Local OBJ',
          'Posed surface geometry only',
          ['No native rig, edit history, garment patterns or animation','Not accepted by this GLB handoff'],
          ['For rig or clips use a GLB export instead.'],
          ['src/studio/rig-export.js','docs/editor.md'])
_register('gnm-coefficients','blocked-incompatible','GNM Head or Body parameters','Humanoit Petite/DNA/face/body records',
          None,['No verified semantic correspondence or equivalent parameter basis'],
          ['Keep the original GNM recipe. Author Petite independently or compare finished meshes.'],
          ['docs/packages.md','src/character/project-migration.js'])
_register('gnm-topology','blocked-incompatible','GNM body/head/skin/UV arrays','Humanoit native editable base',
          None,['GLB intake in the editor is not a generic GNM base registration','Custom fitting, when available, preserves native template topology'],
          ['Do not replace the Petite or GNM vertex array. Preserve separate originals.'],
          ['src/app/dialogs.js','src/epic/export-terms.js','docs/packages.md'])
_register('gnm-garment-refit','blocked-unmapped','Petite pattern or already-bound garment','GNM Body wardrobe',
          None,['A posed garment does not carry verified GNM correspondences, clearance or skin weights'],
          ['Requires a new mesh-registration and garment-fit pipeline, seam/pose tests and rights review.'],
          ['src/clothing/export.js','src/studio/rig-export.js'])
_register('gnm-groom-refit','blocked-unmapped','Humanoit editable .hair or exported hair','GNM scalp',
          None,['No certified root-to-scalp mapping, guide transform or fit test'],
          ['Requires separate surface mapping/root attachment and inspection on the target head.'],
          ['docs/hair.md','src/hair-studio/export-terms.js'])




def routes():
    return {'schema':'xce.humanoit-routes/1','pin':COMMIT,
            'default_connection':'one-way local GLB only; no change to either native character model',
            'upstream_test_level':'workflow audited from pinned source; rights-bearing Petite not bundled or exercised',
            'permissions':'Check third-party terms on each export; no XCE acknowledgement confers upstream rights.',
            'routes':[deepcopy(v) for v in _ROUTE_INDEX.values()]}


def route(goal):
    if type(goal) is not str or goal not in _ROUTE_INDEX:
        raise ValueError('Unknown Humanoit route: choose an ID from the route catalog')
    return deepcopy(_ROUTE_INDEX[goal])


def _native_metadata(path):
    # Refuse a known XCE/GNM result mislabeled as a Humanoit export. Absence of the
    # marker is not positive attribution. Do not expose arbitrary model extras.
    with Path(path).open('rb') as f:
        prefix=f.read(20)
        if len(prefix)!=20 or prefix[:4]!=b'glTF': raise ValueError('Expected binary glTF 2.0')
        n,t=struct.unpack_from('<I4s',prefix,12)
        if t!=b'JSON' or n<2 or n>32*1024*1024:raise ValueError('Cannot inspect bounded GLB JSON')
        d=json.loads(f.read(n))
    if not isinstance(d,dict):raise ValueError('GLB document must be an object')
    return d


def _native_gnm(d):
    generator=d.get('asset',{}).get('generator','')
    if isinstance(generator,str) and 'xce' in generator.lower() and 'gnm' in generator.lower():return True
    for m in d.get('meshes',[]):
        x=m.get('extras') if isinstance(m,dict) else None
        if isinstance(x,dict) and x.get('variant') in ('head','body','openxr-head') and x.get('model_sha256') and ('recipe_sha256' in x or 'source_commit' in x):return True
    return False


def _typed_channels(d):
    # Differentiate a mesh+skin declaration from at least one active skinned
    # primitive and distinguish camera animation from a character clip. This
    # checks layout/count/targets, not physical joint motion or deformation quality.
    nodes=d['nodes'];meshes=d['meshes'];skins=d.get('skins',[]);acs=d['accessors']
    pending=list(d['scenes'][d.get('scene',0)].get('nodes',[]));active=set()
    while pending:
        i=pending.pop()
        if i in active:continue
        active.add(i);pending.extend(nodes[i].get('children',[]))
    joints=set(); morph_nodes={}
    for i in active:
        n=nodes[i]
        if 'mesh' not in n or 'skin' not in n: continue
        js=skins[n['skin']]['joints']
        if not js:continue
        for p in meshes[n['mesh']]['primitives']:
            a=p['attributes']
            if not all(k in a for k in ('POSITION','JOINTS_0','WEIGHTS_0')):continue
            pos,idx,wt=[acs[a[k]] for k in ('POSITION','JOINTS_0','WEIGHTS_0')]
            if (idx['type']!='VEC4' or idx['componentType'] not in (5121,5123) or
                wt['type']!='VEC4' or not(wt['componentType']==5126 or (wt['componentType'] in (5121,5123) and wt.get('normalized') is True)) or
                not idx['count']==wt['count']==pos['count']):continue
            joints.update(js);morph_nodes[i]=max(morph_nodes.get(i,0),len(p.get('targets',[])))
    if not joints: return 0,0
    channels=0
    for a in d.get('animations',[]):
        for c in a['channels']:
            t=c['target']; node=t.get('node');path=t.get('path');s=a['samplers'][c['sampler']]
            if node not in active:continue
            factor=1
            if node in joints and path in ('translation','scale','rotation'):
                want='VEC4' if path=='rotation' else 'VEC3'
            elif node in morph_nodes and path=='weights' and morph_nodes[node]>0:
                want='SCALAR';factor=morph_nodes[node]
            else:continue
            interp=s.get('interpolation','LINEAR')
            if interp not in ('LINEAR','STEP','CUBICSPLINE'):continue
            inp,out=[acs[s[k]] for k in ('input','output')]
            if inp['type']=='SCALAR' and inp['componentType']==5126 and inp['count']>=2 and out['type']==want and out['componentType']==5126 and out['count']==factor*inp['count']*(3 if interp=='CUBICSPLINE' else 1):
                channels+=1
    return len(morph_nodes),channels


def handoff(kind, source, output, *, accept_asset_terms=False, project=None):
    """Stage an explicit agreed local GLB, keeping a project local or unprovided.

    The kind is a declared export purpose; provenance cannot be inferred from
    triangle counts. Stage nothing on a bad route, unsigned rights, or mismatch.
    """
    r=route(kind)
    if r['status']!='local-artifact-handoff':
        raise ValueError(f"{kind}: {r['status']}; "+'; '.join(r['exclusions']))
    if accept_asset_terms is not True: raise ValueError('Explicit confirmation of rights to use this local export is required')
    from xce_humanoit_bridge import inspect_glb, handoff as artifact_handoff
    summary=inspect_glb(source)
    meta=_native_metadata(source)
    if _native_gnm(meta): raise ValueError('Native XCE/GNM GLB is not a Humanoit export; use GNM or generic asset review')
    skin_nodes, motion_channels = _typed_channels(meta)
    if not summary.get('skins') or not summary.get('skinned_mesh_nodes') or not skin_nodes:
        raise ValueError('Expected an exported skinned character, not just a static surface')
    if kind=='animation-glb' and not motion_channels:
        raise ValueError('Animation rig has no multi-key clip channel targeting an active character joint or morph; not an animated character export')
    result=artifact_handoff(source,output,origin='humanoit',accept_asset_terms=True,project=project,expected_source_sha256=summary['sha256'])
    return {'schema':'xce.humanoit-route-handoff/1','route':kind,'source_declared_by_caller':'humanoit',
            'source_provenance_verified':False,'asset_terms_acknowledged':True,'humanoit_source_pin_for_contract':COMMIT,
            'pose_fit_and_visual_quality':'NOT_REVIEWED','native_parameter_transfer':False,'garment_or_groom_refitted':False,
            'character_channels_with_multiple_keys':motion_channels,'active_weighted_mesh_nodes':skin_nodes,
            'observed':{k:summary[k] for k in ('skins','skinned_mesh_nodes','animations','animation_channels','triangles') if k in summary},
            'handoff':result}
