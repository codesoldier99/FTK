# -*- coding: utf-8 -*-
"""配方（料号）系统（2026-12-09）—— 在全部参数表（params.py）上扩展。

为什么要配方
-----------
同一台设备要检测不同的光学元件（不同直径、厚度、镀膜、缺陷标准）。跟产品有关的参数
——检测模型、置信度、判定规则、融合方式、各相机曝光、扫描起点、对焦范围、焦面表——
每换一种料都要改一批。配方把这批参数按料号存成一个文件，工人只需选料号就能开工。

两层参数
--------
* 机器参数（路径、IP、串口、数据库、自检阈值……）：每台机器一份，存在 configs/params.local.yaml。
* 产品参数（params.is_product(p) 为真的那些）：每个料号一份，存在 <配方目录>/<料号>.yaml。
  当前料号本身（XXP_RECIPE）是机器参数，也存在 params.local.yaml。
启动时优先级：启动前已设置的环境变量 > 当前料号的配方 > 本机参数文件 > 代码默认值。
配方里只能有产品参数；机器参数写进配方会被忽略并提示（防止一个料号把别的机器的路径 / IP 带过来）。

配方文件（YAML，可以拷到别的机器用）::

    version: 1
    part_no: FTK-PCX-0800
    name: 平凸透镜 Φ8
    customer: ''
    note: 上表面镀增透膜
    updated_at: '2026-12-09 21:00:00'
    updated_by: admin
    params:                 # 全部产品参数（存全量，不依赖代码默认值以后的变化）
      XXP_MODEL_CONF: 0.25
      XXP_EXPOSURE_FOCU: 7000
      ...

命令行::

    python -m xxp_platform.recipes list
    python -m xxp_platform.recipes show 料号
    python -m xxp_platform.recipes new 料号 名称          # 用当前生效的产品参数建一个
    python -m xxp_platform.recipes use 料号               # 设为当前料号（下次启动生效）
"""
from __future__ import annotations

import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import params as P

yaml = P.yaml
DEFAULT_DIR = P.ROOT / "configs" / "recipes"
RECIPE_KEY = "XXP_RECIPE"
DIR_KEY = "XXP_RECIPE_DIR"
# 料号做文件名：字母数字、- _ . 和中文；不允许路径分隔符等
_PART_RE = re.compile(r"^[0-9A-Za-z一-鿿][0-9A-Za-z一-鿿_.\-]{0,63}$")


def _portable(p: "P.Param", v: Any) -> Any:
    """程序目录下的文件 / 目录存相对路径：配方拷到装在别处的设备上照样能用。"""
    if p.kind in ("file", "dir") and v:
        try:
            return Path(v).resolve().relative_to(P.ROOT.resolve()).as_posix()
        except (ValueError, OSError):
            return v
    return v


def _local(p: "P.Param", v: Any) -> Any:
    if p.kind in ("file", "dir") and v and not os.path.isabs(str(v)):
        return str(P.ROOT / str(v))
    return v


def product_keys() -> List[str]:
    return [p.key for p in P.REGISTRY if P.is_product(p)]


@dataclass
class Recipe:
    part_no: str
    name: str = ""
    customer: str = ""
    note: str = ""
    params: Dict[str, Any] = field(default_factory=dict)
    updated_at: str = ""
    updated_by: str = ""
    path: Optional[Path] = None
    problems: List[str] = field(default_factory=list)

    def value(self, key: str) -> Any:
        return self.params.get(key, P.BY_KEY[key].default)

    def title(self) -> str:
        return f"{self.part_no}  {self.name}".strip()


def valid_part_no(part_no: str) -> Tuple[bool, str]:
    s = (part_no or "").strip()
    if not s:
        return False, "料号不能为空"
    if not _PART_RE.match(s):
        return False, "料号只能用字母、数字、中文和 - _ .（不超过 64 个字符，不能以符号开头）"
    return True, ""


def recipe_dir(environ=None, file_vals: Optional[Dict[str, Any]] = None) -> Path:
    env = os.environ if environ is None else environ
    d = (env.get(DIR_KEY) or "").strip() or ((file_vals or {}).get(DIR_KEY) or "")
    return Path(d) if d else DEFAULT_DIR


def recipe_path(part_no: str, directory: Optional[Path] = None) -> Path:
    return Path(directory or recipe_dir()) / f"{part_no.strip()}.yaml"


def list_recipes(directory: Optional[Path] = None) -> List[Recipe]:
    d = Path(directory or recipe_dir())
    if not d.is_dir():
        return []
    out = []
    for f in sorted(d.glob("*.yaml")):
        if f.name.startswith(("_", ".")):
            continue
        r = load(f)
        if r is not None:
            out.append(r)
    return out


def load(path_or_part: Any, directory: Optional[Path] = None) -> Optional[Recipe]:
    """读一个配方：给路径或料号。不存在返回 None；内容有问题记在 recipe.problems，不抛异常。"""
    path = Path(path_or_part)
    if path.suffix.lower() != ".yaml":
        path = recipe_path(str(path_or_part), directory)
    if not path.exists() or yaml is None:
        return None
    probs: List[str] = []
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as e:
        return Recipe(part_no=path.stem, path=path, problems=[f"{path.name} 格式错误：{e}"])
    if not isinstance(data, dict):
        data = {}
    vals: Dict[str, Any] = {}
    for k, v in (data.get("params") or {}).items():
        p = P.BY_KEY.get(str(k))
        if p is None:
            probs.append(f"未知参数 {k}（已忽略）")
            continue
        if not P.is_product(p):
            probs.append(f"{k}（{p.label}）是机器参数，不能放在配方里（已忽略）")
            continue
        ok, val, msg = P.parse(p, v)
        if ok:
            vals[p.key] = _local(p, val)
        else:
            probs.append(msg)
    part = str(data.get("part_no") or path.stem)
    if part != path.stem:
        probs.append(f"文件名 {path.stem} 与料号 {part} 不一致，以文件名为准")
        part = path.stem
    return Recipe(part_no=part, name=str(data.get("name") or ""), customer=str(data.get("customer") or ""),
                  note=str(data.get("note") or ""), params=vals, updated_at=str(data.get("updated_at") or ""),
                  updated_by=str(data.get("updated_by") or ""), path=path, problems=probs)


def save(recipe: Recipe, directory: Optional[Path] = None, by: str = "") -> Path:
    """写配方：全部产品参数都写（缺的用默认值），旧文件备份为 .bak，原子替换。"""
    ok, msg = valid_part_no(recipe.part_no)
    if not ok:
        raise ValueError(msg)
    if yaml is None:
        raise RuntimeError("缺少 PyYAML，无法保存配方")
    path = recipe_path(recipe.part_no, directory or (recipe.path.parent if recipe.path else None))
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {}
    for k in product_keys():
        body[k] = _portable(P.BY_KEY[k], recipe.params.get(k, P.BY_KEY[k].default))
    recipe.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")
    recipe.updated_by = by or recipe.updated_by
    doc = {"version": 1, "part_no": recipe.part_no, "name": recipe.name, "customer": recipe.customer,
           "note": recipe.note, "updated_at": recipe.updated_at, "updated_by": recipe.updated_by,
           "params": body}
    text = ("# xxp_ui 配方（料号）文件（xxp_platform/recipes.py）。只含产品参数；机器参数在 configs/params.local.yaml。\n"
            + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False))
    if path.exists():
        try:
            path.with_suffix(".yaml.bak").write_bytes(path.read_bytes())
        except OSError:
            pass
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    recipe.path = path
    return path


def delete(part_no: str, directory: Optional[Path] = None) -> bool:
    path = recipe_path(part_no, directory)
    if not path.exists():
        return False
    bak = path.with_suffix(".yaml.deleted")
    os.replace(path, bak)            # 留一份，误删可以改回扩展名恢复
    return True


def from_values(part_no: str, name: str, values: Dict[str, Any], **meta) -> Recipe:
    """用一套参数值（如当前生效值）建配方：只取产品参数。"""
    return Recipe(part_no=part_no.strip(), name=name, params={k: values.get(k, P.BY_KEY[k].default)
                                                            for k in product_keys()}, **meta)


# =============================================================================== 当前料号

def selected_part_no(environ=None, params_path: Optional[Path] = None) -> str:
    """下次启动要用的料号：外部环境变量 > 本机参数文件里的 XXP_RECIPE。"""
    env = os.environ if environ is None else environ
    if RECIPE_KEY in P.external_keys(env):
        return (env.get(RECIPE_KEY) or "").strip()
    vals, _ = P.read_file(Path(params_path) if params_path else P.params_file())
    return str(vals.get(RECIPE_KEY) or "").strip()


def running_part_no(environ=None) -> str:
    """当前这次运行用的料号（启动时已写进环境变量）。"""
    env = os.environ if environ is None else environ
    return (env.get(RECIPE_KEY) or "").strip()


def select(part_no: str, params_path: Optional[Path] = None) -> Path:
    """设为当前料号：写进本机参数文件（重启后生效）。空串 = 不用配方。"""
    part_no = (part_no or "").strip()
    if part_no:
        ok, msg = valid_part_no(part_no)
        if not ok:
            raise ValueError(msg)
    path = Path(params_path) if params_path else P.params_file()
    vals, _ = P.read_file(path)
    if part_no:
        vals[RECIPE_KEY] = part_no
    else:
        vals.pop(RECIPE_KEY, None)
    return P.write_file(path, vals)


def apply(environ, external: List[str]) -> Dict[str, Any]:
    """params.apply_to_environ 调用：参数文件已写入环境变量之后，用当前料号的配方覆盖产品参数。"""
    part = (environ.get(RECIPE_KEY) or "").strip()
    res = {"part_no": part, "applied": [], "errors": []}
    if not part:
        return res
    r = load(part, recipe_dir(environ))
    if r is None:
        res["errors"].append(f"当前料号 {part} 的配方文件不存在（{recipe_path(part, recipe_dir(environ))}），"
                             f"产品参数按本机参数文件 / 默认值")
        return res
    res["errors"].extend(f"配方 {part}：{m}" for m in r.problems)
    for k, v in r.params.items():
        if k in external:
            continue
        s = P.to_env(P.BY_KEY[k], v)
        if s == "":
            environ.pop(k, None)
        else:
            environ[k] = s
        res["applied"].append(k)
    environ["XXP_RECIPE_NAME"] = r.name
    return res


# =============================================================================== 命令行

def _main(argv: List[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "list":
        cur = selected_part_no()
        rs = list_recipes()
        if not rs:
            print(f"（{recipe_dir()} 下没有配方）")
        for r in rs:
            print(f"{'*' if r.part_no == cur else ' '} {r.part_no:<20} {r.name:<20} {r.updated_at}")
        return 0
    if cmd == "show" and len(argv) >= 2:
        r = load(argv[1])
        if r is None:
            print(f"没有料号 {argv[1]}")
            return 1
        print(f"{r.title()}  客户：{r.customer}  备注：{r.note}")
        for k in product_keys():
            p = P.BY_KEY[k]
            print(f"  {k:<26} {P.display(p, r.value(k)):<30} {p.label}")
        for m in r.problems:
            print("  [问题]", m)
        return 0
    if cmd == "new" and len(argv) >= 2:
        r = from_values(argv[1], argv[2] if len(argv) > 2 else "", P.current_values())
        print("已保存", save(r, by="cli"))
        return 0
    if cmd == "use" and len(argv) >= 2:
        print("已设为当前料号（重启生效）：", argv[1], "→", select(argv[1]))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
