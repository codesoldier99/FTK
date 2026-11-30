# World-class machine-vision HMI references → FOCtek xxp_ui SIL

**Date:** 2026-11-09 (Asia/Shanghai)  
**Scope:** `D:\福特科结题\ZDevelop_Confocal\xxp_ui` (`feature/aoi-defect-v31`)  
**Default demo batch:** **9.29**

## Companies & products surveyed

| Company / Product | What we borrowed |
|---|---|
| **Cognex** VisionPro / In-Sight WebHMI | Operator HMI shows live image + results + essential controls; one-click Run; hide engineering formulas. |
| **Keyence** CV-X / VT HMI | Large result canvas; zoom/modal review of a selected site without leaving the run screen. |
| **Omron FH** Run Window | Adjustment vs Run layouts; Run = big image + judgment + compact control area. |
| **MVTec MERLIC** | Image-centered UI; tool library on the left; Designer Frontend widgets. |
| **Basler pylon Viewer** | Left device/feature rail; large image display; status strip around canvas. |
| **ISRA / Vitronic-style AOI** | Tray/wafer map as hero; OK green / NG other colors; click map cell → image. |
| **High-Performance HMI** (ISA / Rockwell) | Low-glare dark/neutral shell; color reserved for abnormal states; KPI strip; text+color. |
| **SmartQuality AOI UI** | Dark navy palette, teal accent; OK/NG status colors never used as brand fill. |

## 8 concrete patterns applied

1. **Dark industrial shell** — deep navy `#0B1220` / panel `#121A2A` (low glare).
2. **Left icon rail** — compact sidebar icons + muted captions (Basler / MERLIC).
3. **Tray map as hero** — `frame_20` / `frame_30` are the main canvas (Omron Run / ISRA map).
4. **Top KPI strip** — OK / NG / Progress / Batch + progress bar (Rockwell Level-1).
5. **One-click Run CTA** — teal **开始检测** with play icon (Cognex / Keyence).
6. **OK green / NG red + text** — chips and hole status labels, not color-only.
7. **Same-page split preview** — right ~56% defect preview; left tray still visible (Keyence zoom + Cognex Display).
8. **Dense-but-airy spacing** — 10–14px margins, 12px radii, high-contrast YaHei UI type.

## Files touched

| File | Change |
|---|---|
| `window/ui_polish.py` | Palette, shell QSS, KPI strip API, preview QSS, run CTA, maximize chrome |
| `window/ui_adapt.py` | Commercial min size 960×640 |
| `window/ui_lixian.py` | Wire shell/KPI/live updates; split preview; tray offset under KPI |
| `docs/REF_UI.md` | This document |

## Not changed (on purpose)

- AoiV31 model wiring / stage2 / training
- Offline scan HAL path
- Launch bats (still `01_启动SIL_演示_929.bat`)

## How to open the 9.29 demo

```text
D:\福特科结题\ZDevelop_Confocal\xxp_ui\01_启动SIL_演示_929.bat
```

Login: `admin` / `123456` → **开始检测**

Click a green/red hole → right-side split preview (← 返回盘面 / Esc). Maximize still works on the frameless chrome.

## Follow-up fix 2026-11-09 evening (full tray)

See `FIX_UI_20261109_fulltray.md`. Summary: fixed `kpi_h` NameError in `ensureTrayLayout`, dynamic 12×12 hole fit, compact KPI chips, unified sidebar icons, regenerated demo batches with `--full` (9.29 = 143 holes).
