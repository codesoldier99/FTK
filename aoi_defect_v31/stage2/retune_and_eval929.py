# -*- coding: utf-8 -*-
from __future__ import annotations
import json, sys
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
from torchvision import models, transforms
import torch.nn as nn

WORK = Path(r'D:\foctek_aoi_work\stage2_review_20261103')
V3 = Path(r'D:\光学表面瑕疵检测数据集_v3')
HOLD = Path(r'D:\foctek_aoi_work\eval_929_v2_reviewed')
PRED_V3VAL = Path(r'D:\foctek_aoi_work\next_20261030\pred_cache\v31_tile_v3val.json')
PRED_929 = Path(r'D:\foctek_aoi_work\next_20261030\pred_cache\v31_tile_929.json')
sys.path.insert(0, r'D:\foctek_aoi_work\next_20261030')
import aoi_lib

CROP, PAD, MIN_SIDE = 160, 1.35, 4.0

def imread(path):
    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)

def crop_box(img, xyxy, pad=PAD, out=CROP):
    H, W = img.shape[:2]
    x1, y1, x2, y2 = xyxy
    bw, bh = max(1.0, x2 - x1), max(1.0, y2 - y1)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    side = max(max(bw, bh) * pad, MIN_SIDE * 2)
    nx1 = int(max(0, np.floor(cx - side / 2)))
    ny1 = int(max(0, np.floor(cy - side / 2)))
    nx2 = int(min(W, np.ceil(cx + side / 2)))
    ny2 = int(min(H, np.ceil(cy + side / 2)))
    if nx2 - nx1 < 2 or ny2 - ny1 < 2:
        return None
    crop = img[ny1:ny2, nx1:nx2]
    if crop.size == 0:
        return None
    return cv2.resize(crop, (out, out), interpolation=cv2.INTER_AREA)

def in_roi(xyxy, cx=1024.0, cy=1024.0, r=1024.0):
    bx = (xyxy[0] + xyxy[2]) / 2
    by = (xyxy[1] + xyxy[3]) / 2
    return (bx - cx) ** 2 + (by - cy) ** 2 <= r * r

class Clf:
    def __init__(self, ckpt_path, device):
        ckpt = torch.load(ckpt_path, map_location=device, weights_only=False)
        self.model = models.resnet18(weights=None)
        self.model.fc = nn.Linear(self.model.fc.in_features, 3)
        self.model.load_state_dict(ckpt['model'])
        self.model.to(device).eval()
        self.device = device
        self.tf = transforms.Compose([
            transforms.ToPILImage(), transforms.ToTensor(),
            transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
        ])
    @torch.no_grad()
    def predict_batch(self, crops_bgr):
        if not crops_bgr:
            return np.zeros((0, 3), np.float32)
        xs = [self.tf(cv2.cvtColor(im, cv2.COLOR_BGR2RGB)) for im in crops_bgr]
        x = torch.stack(xs).to(self.device)
        return torch.softmax(self.model(x), dim=1).cpu().numpy()

def load_gt_dir(img_dir, lab_dir):
    gt = {}
    for ip in sorted(Path(img_dir).glob('*.*')):
        img = imread(ip)
        H, W = (img.shape[0], img.shape[1]) if img is not None else (2048, 2048)
        gt[ip.stem] = aoi_lib.read_yolo(Path(lab_dir) / (ip.stem + '.txt'), W, H)
    return gt

def score_set(raw, img_dir, clf, apply_roi_pre=False):
    scored = {}
    for i, (stem, rec) in enumerate(raw.items()):
        img = None
        for ext in ('.bmp', '.jpg', '.png'):
            p = Path(img_dir) / f'{stem}{ext}'
            if p.exists():
                img = imread(p); break
        crops, base = [], []
        for p in rec['preds']:
            if p['conf'] < 0.05: continue
            if apply_roi_pre and not in_roi(p['xyxy']): continue
            c = crop_box(img, p['xyxy']) if img is not None else None
            if c is None: continue
            crops.append(c); base.append(p)
        preds = []
        if crops:
            probs = []
            for j in range(0, len(crops), 64):
                probs.append(clf.predict_batch(crops[j:j+64]))
            probs = np.concatenate(probs, 0)
            for p, pr in zip(base, probs):
                q = dict(p); q['stage2_defect_p'] = float(pr[0]); q['stage2_cls'] = int(pr.argmax()); preds.append(q)
        scored[stem] = preds
        if i % 100 == 0:
            print(' scored', i, len(raw), flush=True)
    return scored

def main():
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    clf = Clf(WORK / 'weights' / 'best.pt', device)
    print('loading v3val...', flush=True)
    raw_v = json.loads(PRED_V3VAL.read_text(encoding='utf-8'))
    gt_v = load_gt_dir(V3 / 'images' / 'val', V3 / 'labels' / 'val')
    print('scoring v3val (ROI prefilter for tune)...', flush=True)
    scored = score_set(raw_v, V3 / 'images' / 'val', clf, apply_roi_pre=True)
    rows = []
    best = None
    for det_conf in (0.25, 0.30, 0.35):
        for thr in list(np.linspace(0.15, 0.90, 16)) + [0.5, 0.35, 0.25]:
            preds_f = {s: [p for p in ps if p['conf'] >= det_conf and p['stage2_defect_p'] >= thr] for s, ps in scored.items()}
            m = aoi_lib.evaluate(gt_v, preds_f, conf_thr=det_conf)
            w = m['wafer']
            row = {'det_conf': det_conf, 'thr': float(thr), 'sens': w['sens'], 'spec': w['spec'], 'fp': w['fp'], 'fn': w['fn'], 'n_ok': w['n_ok'], 'n_ng': w['n_ng']}
            rows.append(row)
            score = (1000 + w['spec']) if w['sens'] >= 0.99 else (w['sens'] + 0.5 * w['spec'])
            if best is None or score > best[0]:
                best = (score, row)
            print(f"v3val det={det_conf} thr={thr:.3f} sens={w['sens']:.3f} spec={w['spec']:.3f}", flush=True)
    cand = [r for r in rows if r['sens'] >= 0.99]
    chosen = max(cand, key=lambda r: (r['spec'], -r['thr'])) if cand else best[1]
    thr_out = {
        'defect_prob_thr': chosen['thr'], 'det_conf_for_tune': chosen['det_conf'],
        'v3val_sens': chosen['sens'], 'v3val_spec': chosen['spec'],
        'chosen_from': 'v3val wafer metrics with ROI; NOT 9.29', 'prev_crop_f1_thr': 0.875,
    }
    (WORK / 'threshold.json').write_text(json.dumps(thr_out, indent=2), encoding='utf-8')
    (WORK / 'threshold_sweep_v3val.json').write_text(json.dumps({'rows': rows, 'best': chosen}, indent=2), encoding='utf-8')
    print('CHOSEN', thr_out, flush=True)

    print('scoring 9.29...', flush=True)
    raw = json.loads(PRED_929.read_text(encoding='utf-8'))
    gt = load_gt_dir(HOLD / 'images' / 'val', HOLD / 'labels' / 'val')
    scored929 = score_set(raw, HOLD / 'images' / 'val', clf, apply_roi_pre=False)
    (WORK / 'scored_929.json').write_text(json.dumps(scored929), encoding='utf-8')
    thr = thr_out['defect_prob_thr']
    results = {}
    for conf_thr in (0.25, 0.5):
        for name, use_roi, use_s2 in [
            ('v31_tile', False, False),
            ('v31_tile+ROI', True, False),
            ('v31_tile+stage2', False, True),
            ('v31_tile+ROI+stage2', True, True),
            ('v31_tile+stage2_argmax', False, 'argmax'),
            ('v31_tile+ROI+stage2_argmax', True, 'argmax'),
        ]:
            preds_f = {}
            for stem, ps in scored929.items():
                kept = []
                for p in ps:
                    if p['conf'] < conf_thr: continue
                    if use_roi and not in_roi(p['xyxy']): continue
                    if use_s2 is True and p['stage2_defect_p'] < thr: continue
                    if use_s2 == 'argmax' and p.get('stage2_cls', 0) != 0: continue
                    kept.append(p)
                preds_f[stem] = kept
            m = aoi_lib.evaluate(gt, preds_f, conf_thr=conf_thr)
            w = m['wafer']
            key = f'{name}@conf{conf_thr}'
            results[key] = {'wafer': {k: w[k] for k in ('n_ng','n_ok','tp','fn','tn','fp','sens','spec')}, 'fp_stems': w['fp_stems'], 'fn_stems': w['fn_stems'], 'box': m['box']}
            print(f"{key}: sens={w['sens']:.3f} spec={w['spec']:.3f} fp={w['fp']}/{w['n_ok']} fn={w['fn']}/{w['n_ng']}", flush=True)
    out = {'defect_prob_thr': thr, 'threshold_meta': thr_out, 'results': results}
    (WORK / 'EVAL_929.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print('DONE_RETUNE', flush=True)

if __name__ == '__main__':
    main()
