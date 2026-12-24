"""XCE purpose-first workflow recommendations, never auto-executes another workflow."""
from xce_extra_catalog import spec,USES
GOALS={
 'anime':'Tạo nhân vật Anime từ tham số',
 'anime-image':'Tạo nhân vật Anime/tiên hiệp từ ảnh',
 'human-image':'Dựng người mặc trang phục từ ảnh',
 'image3d':'Chuyển ảnh bất kỳ thành 3D có vật liệu',
 'game-rig':'Tạo nhân vật game có xương hoặc kiểm chuyển động',
 'refine':'Nâng chi tiết lưới 3D sẵn có dựa vào ảnh',
 'review':'Chỉnh sửa và kiểm nhiều góc trong Blender',
 'native':'Tạo nhân vật nam/nữ có thể tinh chỉnh trong XCE',
 'tripo-image':'Tripo · ảnh đơn → 3D (chọn TripoSR hoặc TripoSG)'
}
def _stage(i,label,entry,input_kind,output_kind,note,provider=None):
    return {'id':i,'label':label,'entrypoint':entry,'input':input_kind,'output':output_kind,'note':note,'provider':provider}
def routes(goal,use_case,vram=None):
    if goal not in GOALS or use_case not in USES:raise ValueError('Select a valid purpose and usage type first')
    if vram is not None and (type(vram) not in (int,float) or not 0<=vram<=256):raise ValueError('VRAM must be between 0 and 256 GB or unknown')
    review=_stage('review','Kiểm nhiều góc / Blender','scripts/anime_character_studio.py review','local embedded GLB','blend + PNG','Chỉ kiểm biểu cảm thực nếu model có control')
    portable=_stage('portable','Nhập GLB vào XCE','python -m xce.cli image3d import-glb','GLB','portable GLB','Giữ accessor; không tự cấp rig')
    native=_stage('native','Xưởng nhân vật XCE V10','python -m xce.cli native-person-v10','recipe','GLB','Đầu, thân nam/nữ và 4 mức XCE')
    factory=_stage('factory-rig','Factory · nhân vật có xương','python -m xce.cli produce','preset + rig tier','rigged GLB + clips','Luồng Factory đã có rig 20–256; phụ thuộc Factory riêng')
    anime=_stage('anime','Anime · chỉnh tham số','scripts/xce_character_workflows.py run','anime recipe','blend + GLB','Không tự suy 3D từ ảnh')
    pix=_stage('pixal3d','Pixal3D','python -m xce.cli image3d run','image','GLB','Backend đã tích hợp, GPU thực cần kiểm','pixal3d')
    trel=_stage('trellis2','TRELLIS.2','python -m xce.cli image3d run','image','GLB','Linux NVIDIA ≥24 GB theo tài liệu','trellis2')
    def extra(pid,label,inp,out,note):
        p=spec(pid);license=p.get('license',{});blocked=not p.get('ready')
        if use_case!='noncommercial-research' and (p.get('requires_noncommercial_research') or license.get('commercial_allowed') is False):blocked=True
        if use_case=='commercial' and license.get('commercial_allowed') is not True:blocked=True
        if p.get('allowed_uses') and use_case not in p['allowed_uses']:blocked=True
        mins={'pshuman':41,'anigen':18,'supratex':24,'hi3d':None,'charactergen':None,'humannova':None,
              'triposr':p.get('gpu',{}).get('min_vram_gb') or p.get('gpu',{}).get('minimum_vram_gb'),'triposg':p.get('gpu',{}).get('min_vram_gb') or p.get('gpu',{}).get('minimum_vram_gb')}
        if vram is not None and mins[pid] and vram<mins[pid] and p.get('gpu',{}).get('cpu_supported') is not True:blocked=True
        st=_stage(pid,label,'scripts/xce_image3d_extra.py run',inp,out,note,pid)
        st.update(blocked=blocked,reason=p.get('reason'),license=license,gpu=p.get('gpu'),minimum_known_gb=mins[pid])
        if pid in ('triposr','triposg'):
            st.update(device_choices=['cuda','cpu'] if p.get('gpu',{}).get('cpu_supported') is True else ['cuda'],
                      preparation='python XCE.py image3d-extra prepare-plan '+pid+' --cache CACHE',
                      runtime=p.get('runtime'),requires_actual_inference=True)
            if vram is not None and mins[pid] and vram<mins[pid] and p.get('gpu',{}).get('cpu_supported') is True:
                st['hardware_note']='Chọn CPU cục bộ; có thể rất chậm. Chưa kiểm runtime thực tế.'

        return st
    char=extra('charactergen','CharacterGen','4 view PNG / image','GLB','Ảnh→4 góc bị hạn chế; chỉ dùng stage đã chuẩn bị hợp lệ')
    human=extra('humannova','HumanNOVA','image','unverified mesh','Chưa có xuất lưới được xác minh trong CLI nguồn')
    ps=extra('pshuman','PSHuman','image','OBJ','Nghiên cứu, phụ thuộc SMPL/PIXIE; OBJ cần chuyển an toàn sang GLB')
    refine=extra('hi3d','Hi3D · nâng chi tiết','image + GLB','geometry-only GLB','Không giữ material, skin hay rig; giữ bản gốc')
    supra=extra('supratex','SUPRA-Tex · PBR','RGBA image','PBR GLB','Không dùng như bộ tô mọi GLB; model điều khoản nghiên cứu')
    rig=extra('anigen','AniGen · lưới & xương','image','rigged GLB','Phụ thuộc DSINE-hub nghiên cứu; không phải rig một GLB có sẵn')
    sr=extra('triposr','TripoSR · ảnh → lưới','ảnh đơn đã tách nền','GLB hình học tĩnh','CPU/CUDA tùy môi trường; không tự cấp rig, không thay bộ mặt native XCE')
    sg=extra('triposg','TripoSG · ảnh → lưới','ảnh RGBA đã tách nền','GLB hình học tĩnh','CUDA; không tự cấp rig hay bảo đảm texture/nhân vật')
    options={
      'anime':([anime],[]),
      'anime-image':([pix,portable,review],[char,trel,sr,sg]),
      'human-image':([pix,portable,review],[human,ps,trel,sr,sg]),
      'image3d':([pix,portable,review],[trel,supra,sr,sg]),
      'tripo-image':([sr,portable,review],[sg]),
      'game-rig':([factory,review],[rig]),
      'refine':([refine,portable,review],[]),
      'review':([review],[]),
      'native':([native,review],[])
    }
    primary,alternates=options[goal]
    if goal=='game-rig' and not rig['blocked']:primary=[rig,portable,review];alternates=[factory,native]
    if goal=='human-image' and not ps['blocked']:alternates.insert(0,ps) if ps not in alternates else None
    if vram is not None and vram==0:
        for s in primary+alternates:
            if s.get('provider') and s.get('gpu',{}).get('cpu_supported') is not True:s['blocked']=True;s['hardware_note']='Không CUDA; không thể suy luận GPU trên máy này'
    return {'schema':'xce.workflow-route/1','goal':goal,'goal_label':GOALS[goal],'use_case':use_case,'vram_gb':vram,
            'recommended':primary,'alternatives':alternates,'optional_handoff':refine if goal in ('image3d','anime-image','human-image','tripo-image') else None,
            'notice':('Chọn MỘT trong TripoSR (CPU/CUDA) hoặc TripoSG (CUDA), không chạy nối hai model tự động. Chuẩn bị nguồn + trọng số qua một kế hoạch cho backend đã chọn. Không bảo đảm rig, texture, độ giống hay chất lượng. ' if goal=='tripo-image' else '')+'Đề xuất tuyến, không tự tải, không tự chạy, không chứng minh chất lượng. Có thể đổi mục đích bất cứ lúc nào.'}
