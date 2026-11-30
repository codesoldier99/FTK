# -*- coding: utf-8 -*-
from __future__ import annotations
import csv, json, sys, time
from pathlib import Path
# --- aoi_defect_v31 package bootstrap (prefer local detect/) ---
_PKG = Path(__file__).resolve().parents[1]
_DET = _PKG / "detect"
_ROI = _PKG / "roi"
for _p in (_DET, _ROI, _PKG):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
# --- end bootstrap ---
import cv2, numpy as np, torch
from ultralytics import YOLO
from torchvision.ops import batched_nms
from torchvision import models, transforms
import torch.nn as nn

WORK = Path(r"D:\foctek_aoi_work\stage2_review_20261103")
OK_POOL = Path(r"D:\foctek_aoi_work\ok_pool_20261103")
WEIGHTS = Path(r"D:\光学表面瑕疵检测_runs\yolo11m_defect_v31_tile\weights\best.pt")
sys.path.insert(0, r"D:\foctek_aoi_work\next_20261030")
import aoi_lib

CROP, PAD, MIN_SIDE = 160, 1.35, 4.0

def imread(path):
    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)

def crop_box(img, xyxy, pad=PAD, out=CROP):
    H, W = img.shape[:2]
    x1,y1,x2,y2 = xyxy
    bw,bh = max(1.0,x2-x1), max(1.0,y2-y1)
    cx,cy = (x1+x2)/2, (y1+y2)/2
    side = max(max(bw,bh)*pad, MIN_SIDE*2)
    nx1=int(max(0,np.floor(cx-side/2))); ny1=int(max(0,np.floor(cy-side/2)))
    nx2=int(min(W,np.ceil(cx+side/2))); ny2=int(min(H,np.ceil(cy+side/2)))
    if nx2-nx1<2 or ny2-ny1<2: return None
    crop=img[ny1:ny2,nx1:nx2]
    if crop.size==0: return None
    return cv2.resize(crop,(out,out),interpolation=cv2.INTER_AREA)

def in_roi(xyxy,cx=1024.,cy=1024.,r=1024.):
    bx=(xyxy[0]+xyxy[2])/2; by=(xyxy[1]+xyxy[3])/2
    return (bx-cx)**2+(by-cy)**2 <= r*r

def tiles_for(L,TILE=1024,OVL=0.2):
    if L<=TILE: return [0]
    step=int(TILE*(1-OVL)); xs=list(range(0,L-TILE+1,step))
    if xs[-1]!=L-TILE: xs.append(L-TILE)
    return xs

def predict_tile(model,img,conf=0.05):
    H,W=img.shape[:2]; TILE=1024; crops=[]; offs=[]
    for yy in tiles_for(H):
        for xx in tiles_for(W):
            crops.append(img[yy:yy+TILE,xx:xx+TILE]); offs.append((xx,yy))
    rs=[]
    for k in range(0,len(crops),3):
        rs += model.predict(crops[k:k+3], imgsz=1024, conf=conf, iou=0.7, verbose=False)
    B,C,K=[],[],[]
    for rr,(xx,yy) in zip(rs,offs):
        b=rr.boxes.xyxy.cpu().clone()
        if len(b)==0: continue
        b[:,[0,2]]+=xx; b[:,[1,3]]+=yy
        B.append(b); C.append(rr.boxes.conf.cpu()); K.append(rr.boxes.cls.cpu())
    if B:
        B=torch.cat(B); C=torch.cat(C); K=torch.cat(K)
        keep=batched_nms(B,C,K.long(),0.5)
        B,C,K=B[keep].numpy(),C[keep].numpy(),K[keep].numpy()
    else:
        B,C,K=np.zeros((0,4)),np.zeros(0),np.zeros(0)
    return [{"xyxy":[float(x) for x in b],"conf":float(c),"cls":int(k)} for b,c,k in zip(B,C,K)]

class Clf:
    def __init__(self,ckpt,device):
        ck=torch.load(ckpt,map_location=device,weights_only=False)
        self.model=models.resnet18(weights=None)
        self.model.fc=nn.Linear(self.model.fc.in_features,3)
        self.model.load_state_dict(ck["model"]); self.model.to(device).eval(); self.device=device
        self.tf=transforms.Compose([transforms.ToPILImage(),transforms.ToTensor(),transforms.Normalize([0.485,0.456,0.406],[0.229,0.224,0.225])])
    @torch.no_grad()
    def predict_batch(self,crops):
        if not crops: return np.zeros((0,3),np.float32)
        xs=[self.tf(cv2.cvtColor(im,cv2.COLOR_BGR2RGB)) for im in crops]
        return torch.softmax(self.model(torch.stack(xs).to(self.device)),1).cpu().numpy()

def main():
    thr=json.loads((WORK/"threshold.json").read_text(encoding="utf-8"))["defect_prob_thr"]
    rows=[r for r in csv.DictReader(open(OK_POOL/"manifest.csv",encoding="utf-8")) if r["split"]=="heldout_ok_eval"]
    rows=sorted(rows, key=lambda r:int(r["stem"]) if r["stem"].isdigit() else r["stem"])
    print("heldout",len(rows),"thr",thr,flush=True)
    cache_path=WORK/"pred_cache_newok_heldout.json"
    cache=json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    model=YOLO(str(WEIGHTS))
    device=torch.device("cuda" if torch.cuda.is_available() else "cpu")
    clf=Clf(WORK/"weights"/"best.pt", device)
    t0=time.time()
    for i,r in enumerate(rows):
        stem=r["stem"]
        if stem in cache: continue
        img=imread(r["path"])
        preds=predict_tile(model,img,conf=0.05)
        # score stage2
        crops=[]; base=[]
        for p in preds:
            c=crop_box(img,p["xyxy"])
            if c is None: continue
            crops.append(c); base.append(p)
        scored=[]
        if crops:
            probs=[]
            for j in range(0,len(crops),64):
                probs.append(clf.predict_batch(crops[j:j+64]))
            probs=np.concatenate(probs,0)
            for p,pr in zip(base,probs):
                q=dict(p); q["stage2_defect_p"]=float(pr[0]); q["stage2_cls"]=int(pr.argmax()); scored.append(q)
        cache[stem]={"path":r["path"],"preds":scored}
        if i%20==0:
            print(f"infer {i}/{len(rows)} elapsed={time.time()-t0:.1f}",flush=True)
            cache_path.write_text(json.dumps(cache),encoding="utf-8")
    cache_path.write_text(json.dumps(cache),encoding="utf-8")
    summary={}
    for conf_thr in (0.25,0.5):
        for name,use_roi,use_s2 in [
            ("v31_tile",False,False),("v31_tile+ROI",True,False),
            ("v31_tile+stage2",False,True),("v31_tile+ROI+stage2",True,True),
            ("v31_tile+stage2_argmax",False,"argmax"),("v31_tile+ROI+stage2_argmax",True,"argmax"),
        ]:
            tn=fp=0; fp_stems=[]
            for r in rows:
                stem=r["stem"]; ps=cache[stem]["preds"]
                kept=[]
                for p in ps:
                    if p["conf"]<conf_thr: continue
                    if use_roi and not in_roi(p["xyxy"]): continue
                    if use_s2 is True and p.get("stage2_defect_p",1)<thr: continue
                    if use_s2=="argmax" and p.get("stage2_cls",0)!=0: continue
                    if aoi_lib.area(p["xyxy"])<9: continue
                    kept.append(p)
                if kept: fp+=1; fp_stems.append(stem)
                else: tn+=1
            key=f"{name}@conf{conf_thr}"
            summary[key]={"n":tn+fp,"tn":tn,"fp":fp,"spec":tn/max(tn+fp,1),"fp_stems":fp_stems[:40],"n_fp_stems":len(fp_stems)}
            print(f"newOK {key}: spec={summary[key]['spec']:.3f} ({tn}/{tn+fp})",flush=True)
    (WORK/"EVAL_NEWOK.json").write_text(json.dumps({"defect_prob_thr":thr,"results":summary},ensure_ascii=False,indent=2),encoding="utf-8")
    print("DONE_NEWOK",flush=True)

if __name__=="__main__":
    main()
