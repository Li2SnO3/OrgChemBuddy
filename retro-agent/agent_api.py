# -*- coding: utf-8 -*-
"""OrgChemBuddy · 机理匹配版后端。

只保留：机理库检索、路线文字/图片/PDF 解析、结构绘制渲染、设置。
逆合成路径生成/规划/版本追问等逻辑已移除。
"""
from pathlib import Path
import hashlib
import hmac
import os

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import image_structure
import molecule_vision
import match_cache
import mechanism_lib
import mechanism_match_service
from settings_api import router as settings_router

PROJECT_ROOT = Path(__file__).resolve().parent
STATIC_DIR = PROJECT_ROOT / "static"
MECHANISM_IMAGES = PROJECT_ROOT / "mechanism_library" / "images"
ACCESS_TOKEN = os.environ.get("ORGCHEMBUDDY_ACCESS_TOKEN", "").strip()
ACCESS_COOKIE = "ocb_gate"


def _gate_cookie_value() -> str:
    return hashlib.sha256(("ocb-gate:" + ACCESS_TOKEN).encode("utf-8")).hexdigest()


def _gate_page(message: str = "") -> str:
    error = f'<p class="err">{message}</p>' if message else ""
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>OrgChemBuddy 访问验证</title>
<style>body{{font-family:-apple-system,"Microsoft YaHei",sans-serif;background:#0b1b3a;color:#eef5fb;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0}}
.box{{background:#0f2547;border:1px solid #31527a;border-radius:18px;padding:28px;width:min(420px,90vw)}}
h1{{margin:0 0 8px;font-size:22px}}p{{color:#b9cce3;font-size:14px;line-height:1.6}}input{{width:100%;box-sizing:border-box;padding:13px;border-radius:10px;border:1px solid #3a5c86;background:#08162d;color:white;font-size:16px;margin:12px 0}}
button{{width:100%;padding:13px;border:0;border-radius:10px;background:#d4b06a;color:#1d1606;font-weight:700;font-size:15px}}.err{{color:#ffb3a7}}</style></head>
<body><div class="box"><h1>OrgChemBuddy</h1><p>请输入访问口令。口令由项目维护者提供，只保存在此设备的 Cookie 中。</p>{error}
<form method="get" action="/gate"><input type="password" name="key" autofocus autocomplete="off" placeholder="访问口令"><button type="submit">进入</button></form></div></body></html>"""

app = FastAPI(
    title="OrgChemBuddy · 机理匹配",
    description="路线 → 反应机理图库检索",
    version="3.2.1",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(settings_router)


@app.middleware("http")
async def disable_html_cache(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path in ("/", "/settings", "/mechanisms", "/mechanism-match") or path.endswith(".html"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response


@app.middleware("http")
async def access_gate(request, call_next):
    """Optional access token for a public deployment.

    Set ORGCHEMBUDDY_ACCESS_TOKEN to require a one-time password; the browser
    receives an HttpOnly cookie after /gate?key=... and subsequent API calls
    use that cookie. Leave it unset for local/self-hosted use.
    """
    if not ACCESS_TOKEN:
        return await call_next(request)
    path = request.url.path
    if path in ("/gate", "/health", "/favicon.ico"):
        return await call_next(request)
    cookie = request.cookies.get(ACCESS_COOKIE, "")
    if hmac.compare_digest(cookie, _gate_cookie_value()):
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"detail": "需要访问口令"}, status_code=401)
    return RedirectResponse("/gate", status_code=303)


@app.get("/gate")
def access_gate_page(key: str = ""):
    if not ACCESS_TOKEN:
        return RedirectResponse("/mechanism-match", status_code=303)
    if not hmac.compare_digest(key, ACCESS_TOKEN):
        return HTMLResponse(_gate_page("访问口令不正确，请重新输入。" if key else ""), status_code=401 if key else 200)
    response = RedirectResponse("/mechanism-match", status_code=303)
    response.set_cookie(
        ACCESS_COOKIE,
        _gate_cookie_value(),
        max_age=60 * 60 * 24 * 30,
        httponly=True,
        samesite="lax",
    )
    return response


@app.get("/health")
def healthcheck() -> dict:
    return {"status": "ok", "mode": "mechanism-only", "version": "3.2.1"}


@app.get("/api/structure")
def structure_image(smiles: str):
    """SMILES → SVG，用于画结构预览与路线图。"""
    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem, Draw
    except Exception as exc:
        raise HTTPException(status_code=503, detail="RDKit 不可用") from exc
    mol = Chem.MolFromSmiles(smiles or "")
    if mol is None:
        raise HTTPException(status_code=400, detail="SMILES 无法解析")
    mol = Chem.RemoveHs(mol)
    AllChem.Compute2DCoords(mol)
    try:
        svg = Draw.MolsToGridImage([mol], molsPerRow=1, subImgSize=(320, 240), useSVG=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"结构渲染失败：{exc}") from exc
    if not svg:
        raise HTTPException(status_code=500, detail="结构渲染为空")
    return Response(
        content=svg,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


class MatchRouteRequest(BaseModel):
    text: str = ""


class QuickDesignRequest(BaseModel):
    text: str = ""


class FollowUpRequest(BaseModel):
    question: str = ""
    route_text: str = ""
    steps: list = []
    history: list = []


class CompleteRouteRequest(BaseModel):
    text: str = ""


class ConditionsRequest(BaseModel):
    steps: list[dict] = []


class LabManualRequest(BaseModel):
    steps: list[dict] = []


def _as_condition_list(value) -> list:
    """conditions 归一化成 list[str]：字符串不再被逐字符拆开（audit F05）；℃ 统一成 °C。"""
    if isinstance(value, str):
        items = [value] if value.strip() else []
    elif isinstance(value, (list, tuple)):
        items = [str(x) for x in value if str(x).strip()]
    else:
        items = []
    return [x.replace("℃", "°C") for x in items]


@app.post("/api/mechanism/match-route")
def mechanism_match_route(request: MatchRouteRequest) -> dict:
    return mechanism_match_service.analyze_route(request.text or "")


@app.post("/api/mechanism/quick-design")
def mechanism_quick_design(request: QuickDesignRequest) -> dict:
    return mechanism_match_service.quick_design(request.text or "")


@app.post("/api/mechanism/follow-up")
def mechanism_follow_up(request: FollowUpRequest) -> dict:
    return mechanism_match_service.answer_follow_up(
        request.question or "", request.route_text or "",
        request.steps or [], request.history or [],
    )


@app.post("/api/mechanism/conditions")
def mechanism_conditions(request: ConditionsRequest) -> dict:
    """根据已匹配的步骤生成实验条件参数表（复用旧版 experiment_design）。"""
    import experiment_design

    parsed = []
    input_conditions = []
    for s in (request.steps or [])[:12]:
        if not isinstance(s, dict):
            continue
        sa = str(s.get("from_smiles") or s.get("from") or "").strip()
        sb = str(s.get("to_smiles") or s.get("to") or "").strip()
        if not sa or not sb:
            continue
        cond = _as_condition_list(s.get("conditions"))
        if cond:
            input_conditions.append("；".join(cond))
        parsed.append({
            "from_smiles": sa,
            "to_smiles": sb,
            "reaction_type": str(s.get("reaction_type") or ""),
            "conditions": cond,
            "mechanisms": s.get("mechanisms") or [],
        })
    if not parsed:
        return {"ok": False, "error": "没有可用的步骤，无法生成条件表。"}

    # experiment_design 的 steps_history 是逆推顺序；这里由正向步骤反向构造。
    steps_history = []
    for i, p in enumerate(reversed(parsed)):
        steps_history.append({
            "step_number": len(parsed) - i,
            "target_smiles": p["to_smiles"],
            "expanded_smiles": p["from_smiles"],
            "reaction_type": p["reaction_type"],
            "reaction_condition": p["conditions"],
            "reaction_template": "",
            "mechanisms": p.get("mechanisms") or [],
        })

    synthetic = {
        "parsed_request": {"target_name": parsed[-1].get("to_smiles") or ""},
        "planning_result": {"data": {
            "mode": "multi_step",
            "target_molecule": {"smiles": parsed[-1].get("to_smiles") or ""},
            "all_routes": [{
                "route_rank": 1,
                "source": "mechanism-match",
                "steps_history": steps_history,
            }],
        }},
    }
    try:
        design = experiment_design.build_experiment_design(synthetic)
    except Exception as exc:
        return {"ok": False, "error": f"条件表生成失败：{exc}"}
    return {
        "ok": True,
        "design": design,
        "safety_notice": mechanism_match_service.SAFETY_NOTICE,
        "credibility": mechanism_match_service.conditions_credibility(input_conditions),
    }


def _steps_to_synthetic(steps: list) -> tuple[list, dict]:
    parsed = []
    for s in (steps or [])[:12]:
        if not isinstance(s, dict):
            continue
        sa = str(s.get("from_smiles") or s.get("from") or "").strip()
        sb = str(s.get("to_smiles") or s.get("to") or "").strip()
        if not sa or not sb:
            continue
        parsed.append({
            "from_smiles": sa,
            "to_smiles": sb,
            "reaction_type": str(s.get("reaction_type") or ""),
            "conditions": _as_condition_list(s.get("conditions")),
            "mechanisms": s.get("mechanisms") or [],
        })
    steps_history = []
    for i, p in enumerate(reversed(parsed)):
        steps_history.append({
            "step_number": len(parsed) - i,
            "target_smiles": p["to_smiles"],
            "expanded_smiles": p["from_smiles"],
            "reaction_type": p["reaction_type"],
            "reaction_condition": p["conditions"],
            "reaction_template": "",
            "mechanisms": p.get("mechanisms") or [],
        })
    synthetic = {
        "parsed_request": {"target_name": parsed[-1].get("to_smiles") if parsed else ""},
        "planning_result": {"data": {
            "mode": "multi_step",
            "target_molecule": {"smiles": parsed[-1].get("to_smiles") if parsed else ""},
            "all_routes": [{
                "route_rank": 1,
                "source": "mechanism-match",
                "steps_history": steps_history,
            }],
        }},
    }
    return parsed, synthetic


@app.post("/api/mechanism/lab-manual")
def mechanism_lab_manual(request: LabManualRequest) -> dict:
    """根据已匹配步骤生成可打印的实验预习报告（HTML）。"""
    from pathlib import Path as _Path
    import re as _re
    from datetime import datetime

    import experiment_design
    import lab_manual
    from config_store import get_lab_profile

    parsed, synthetic = _steps_to_synthetic(request.steps or [])
    if not parsed:
        return {"ok": False, "error": "没有可用的步骤，无法生成实验报告。"}
    try:
        design = experiment_design.build_experiment_design(synthetic)
        target = parsed[-1].get("to_smiles") or ""
        try:
            from rdkit import Chem
            from rdkit.Chem import Descriptors
            mol = Chem.MolFromSmiles(target)
            if mol is not None:
                synthetic["planning_result"]["data"]["target_molecule"]["molecular_weight"] = round(Descriptors.MolWt(mol), 2)
        except Exception:
            pass
        design_route = ((design.get("routes") or [{}])[0]) if design else {}
        structures = {}
        try:
            import base64
            from rdkit import Chem
            from rdkit.Chem import Draw
            values = [target]
            for row in design_route.get("steps") or []:
                values.append(row.get("substrate_smiles") or "")
                values.append(row.get("product_smiles") or "")
                for reagent in row.get("reagents") or []:
                    values.append(reagent.get("name") or "")
            for smi in values:
                smi = str(smi or "").strip()
                if not smi or smi in structures:
                    continue
                mol = Chem.MolFromSmiles(smi)
                if mol is None:
                    continue
                svg = Draw.MolsToGridImage([mol], molsPerRow=1, subImgSize=(360, 260), useSVG=True)
                if svg:
                    structures[smi] = "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")
        except Exception:
            structures = {}
        questions = {"questions": [
            f"第 {len(parsed)} 步的关键中间体是什么？为什么？",
            "这条路线中哪一步最可能是决速步？你会如何用实验现象判断？",
            "如果某一步产率偏低，优先排查原料、溶剂、温度、后处理中的哪一项？",
        ]}
        out_dir = PROJECT_ROOT / "user_output" / "lab_manuals"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = out_dir / f"lab_manual_{stamp}.html"
        path = lab_manual.generate_lab_manual(
            synthetic,
            safety_report={"routes": []},
            experiment_design=design,
            teaching_questions=questions,
            output_path=out_path,
            lab=get_lab_profile(),
            structures=structures,
        )
        if not path:
            return {"ok": False, "error": "实验报告生成失败。"}
        return {
            "ok": True,
            "url": f"/lab-manual/{path.name}",
            "filename": path.name,
            "safety_notice": mechanism_match_service.SAFETY_NOTICE,
            "credibility": mechanism_match_service.conditions_credibility([]),
        }
    except Exception as exc:
        return {"ok": False, "error": f"实验报告生成失败：{exc}"}


@app.get("/lab-manual/{filename}")
def lab_manual_file(filename: str):
    import re as _re
    from fastapi.responses import FileResponse

    if not _re.fullmatch(r"lab_manual_[0-9_]+\.html", filename or ""):
        raise HTTPException(status_code=404, detail="not found")
    path = PROJECT_ROOT / "user_output" / "lab_manuals" / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(path, media_type="text/html")


@app.post("/api/route/complete")
def complete_route(request: CompleteRouteRequest) -> dict:
    """可选功能：把「起点 + 目标」先补全成 2–5 步路线，再交给机理匹配。"""
    import re

    text = (request.text or "").strip()
    if not text:
        return {"ok": False, "error": "请先输入起点和目标分子。"}
    parts = [part.strip() for part in re.split(r"→|>>|->", text)]
    if len(parts) > 2:
        return {"ok": False, "error": "深度设计只需要起点和终点。已有中间体请使用快速设计。"}
    if len(parts) == 2:
        if not all(parts):
            return {"ok": False, "error": "请补齐箭头两端的分子。"}
        # Keep both SMILES intact at the end so fast_parse can read them directly.
        prompt = f"请设计 2-5 步路线，以 {parts[0]} 为原料，合成 {parts[1]}"
    else:
        prompt = re.sub(r"为起点", "为原料", text)
        if "步" not in prompt:
            prompt += "，请补全为 2-5 步完整路线"

    try:
        import pipeline
        result = pipeline.run_query(prompt, lang="zh")
    except Exception as exc:
        return {"ok": False, "error": f"路线补全失败：{exc}"}

    data = ((result or {}).get("planning_result") or {}).get("data") or {}
    routes = data.get("all_routes") or []
    route = None
    # 优先使用模板引擎路线；只有没有引擎路线时才用 LLM 补充路线
    for r in routes:
        if (r or {}).get("source") != "llm":
            route = r
            break
    if route is None and routes:
        route = routes[0]
    if route is None:
        route = data.get("recommended_route")
    if not isinstance(route, dict):
        return {"ok": False, "error": "没有生成可用路线，请换一种起点/目标描述再试。"}

    history = route.get("steps_history") or []
    if not isinstance(history, list) or not history:
        return {"ok": False, "error": "路线补全结果为空，请换一种描述再试。"}

    forward = list(reversed(history))
    parsed = []
    route_lines = []
    for step in forward[:8]:
        if not isinstance(step, dict):
            continue
        from_smi = str(step.get("expanded_smiles") or "").strip()
        to_smi = str(step.get("target_smiles") or "").strip()
        if not from_smi or not to_smi:
            continue
        route_lines.append(f"{from_smi} >> {to_smi}")
        parsed.append({
            "substrate_name": from_smi,
            "product_name": to_smi,
            "substrate_smiles": from_smi,
            "product_smiles": to_smi,
            "reaction_type": str(step.get("reaction_type") or ""),
            "mechanism_keywords": [],
        })
    if not parsed:
        return {"ok": False, "error": "路线补全结果缺少有效步骤。"}

    matched = mechanism_match_service._match_parsed(parsed)
    if str(route.get("source") or "").strip().lower() == "llm":
        matched = mechanism_match_service.add_llm_route_source(matched)
    route_text = "\n".join(route_lines)

    # 补全路线也写入匹配缓存，这样左侧历史会立即出现，点开还能秒回结果。
    if matched.get("ok"):
        def _query_label(q: str) -> str:
            s = re.sub(r"\s+", " ", (q or "").strip().strip("。；;，, "))
            m = re.search(r"(?:以)?\s*(.+?)\s*为(?:起点|原料).*?(?:合成|制备|得到)\s*(.+)$", s)
            if m:
                a = m.group(1).strip("，,。 ;；")
                b = m.group(2).strip("，,。 ;；")
                if a and b:
                    return f"{a}→{b}"
            m = re.search(r"(.+?)(?:→|>>)(.+)$", s)
            if m:
                return f"{m.group(1).strip()}→{m.group(2).strip()}"
            return s[:48]

        cached_result = dict(matched)
        cached_result["cached"] = False
        cached_result["elapsed_ms"] = 0
        match_cache.put(route_text, cached_result, label=_query_label(text))

    return {
        "ok": bool(matched.get("ok")),
        "route_text": route_text,
        "source": route.get("source") or "unknown",
        "n_steps": len(parsed),
        "steps": matched.get("steps") or [],
        "credibility": matched.get("credibility") or {},
        "error": matched.get("error") or "",
    }


@app.post("/api/mechanism/image-to-structure")
def mechanism_image_to_structure(request: Request, file: UploadFile = File(...), assist: bool = False) -> dict:
    # The optional vision model is only run by an explicit request from the local UI.
    origin = request.headers.get("origin")
    local = (request.client is not None and request.client.host in ("127.0.0.1", "::1")
             and request.url.hostname in ("127.0.0.1", "::1", "localhost")
             and (not origin or origin == str(request.base_url).rstrip("/")))
    if assist and not local:
        raise HTTPException(status_code=403, detail="请在本机使用辅助识别。")
    data = file.file.read(image_structure.MAX_BYTES + 1)
    if assist:
        return molecule_vision.read_single(data)
    result = image_structure.image_to_smiles(data)
    if local and not result["ok"] and molecule_vision.available():
        result["can_assist"] = True
    return result


class StructurePreviewRequest(BaseModel):
    smiles: str


@app.post("/api/mechanism/structure-preview")
def mechanism_structure_preview(req: StructurePreviewRequest) -> dict:
    return image_structure.structure_preview(req.smiles)


@app.post("/api/mechanism/extract")
async def mechanism_extract(file: UploadFile = File(...)) -> dict:
    import tempfile
    from pathlib import Path as _P

    name = file.filename or "upload"
    suffix = _P(name).suffix.lower()
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件为空。")
    tmp = _P(tempfile.mkstemp(suffix=suffix or ".bin")[1])
    try:
        tmp.write_bytes(data)
        if suffix == ".pdf":
            text = mechanism_match_service.extract_pdf_text(tmp)
        else:
            text = mechanism_match_service.extract_image_text(tmp)
        if not (text or "").strip():
            raise HTTPException(status_code=400, detail="没有提取到文字；扫描版 PDF 请转成图片再上传。")
        return {"ok": True, "text": text.strip(), "chars": len(text.strip())}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"提取失败：{exc}") from exc
    finally:
        try:
            tmp.unlink()
        except Exception:
            pass


@app.get("/api/mechanism/library")
def mechanism_library_api(q: str = "", group: str = "") -> dict:
    return mechanism_lib.library(q, group)


@app.get("/api/mechanism/cache")
def mechanism_cache_stats() -> dict:
    return match_cache.stats()


@app.get("/api/mechanism/history")
def mechanism_history(limit: int = 40) -> dict:
    return match_cache.history(limit)


@app.delete("/api/mechanism/history/{entry_id}")
def mechanism_history_delete(entry_id: str) -> dict:
    return {"ok": bool(match_cache.delete_entry(entry_id))}


@app.delete("/api/mechanism/cache")
def mechanism_cache_clear() -> dict:
    return {"ok": True, "deleted": match_cache.clear()}


MECHANISM_IMAGES.mkdir(parents=True, exist_ok=True)
app.mount("/mechanism-images", StaticFiles(directory=str(MECHANISM_IMAGES)), name="mechanism_images")


@app.get("/")
def serve_frontend():
    return FileResponse(str(STATIC_DIR / "mechanism_match.html"))


@app.get("/mechanism-match")
def serve_match():
    return FileResponse(str(STATIC_DIR / "mechanism_match.html"))


@app.get("/mechanisms")
def mechanisms_page():
    return FileResponse(str(STATIC_DIR / "mechanisms.html"))


@app.get("/settings")
def serve_settings():
    return FileResponse(str(STATIC_DIR / "settings.html"))


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
