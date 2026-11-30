"""Orchestrate and resume the TECH-001 live product workflow."""

from datetime import datetime
from html import escape, unescape
from pathlib import Path

import agent
import image_service
import references
from collector import brief, read_collector

STAGES = ("prepare", "understand", "reference", "plan", "render", "review")
LABELS = dict(zip(STAGES, ("采集与证据准备", "多模态商品理解与俄语事实文案", "Ozon 参考套图分析",
                          "卖点与套图规划", "图卡渲染", "视觉质检")))
ROOT = Path(__file__).resolve().parent
JOB = "run.json"


class Blocked(ValueError):
    """A missing real input or human decision makes the current stage ineligible."""


def default_folder(offer_id):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    return ROOT / "runs" / f"{offer_id}-{stamp}"


def reasoning_settings():
    values = agent.env_values()
    values["REASONING_API_KEY"] = agent.reasoning_key(values)
    keys = ("REASONING_ENDPOINT", "REASONING_MODEL", "REASONING_API_KEY")
    missing = [key for key in keys if not values.get(key)]
    if missing:
        names = ["供应商 API Key（DASHSCOPE_API_KEY、OPENAI_API_KEY 或 REASONING_API_KEY）"
                 if key == "REASONING_API_KEY" else key for key in missing]
        raise Blocked("运行环境或项目 .env 缺少：" + "、".join(names))
    settings = tuple(values[key] for key in keys)
    if not agent.https_url(settings[0]):
        raise Blocked("REASONING_ENDPOINT 需要填写实际的 HTTPS 接口完整地址。")
    protocol = values.get("REASONING_PROTOCOL", "responses")
    if protocol not in ("responses", "chat_completions"):
        raise Blocked("REASONING_PROTOCOL 请选择 responses 或 chat_completions。")
    return (*settings, protocol)


def asset_imports(path):
    if not path:
        return {}
    mapping = agent.read(path)
    if not isinstance(mapping, dict) or not all(isinstance(name, str) and name for name in mapping.values()):
        raise ValueError("素材映射需要是图片 URL 到本地文件路径的 JSON 对象。")
    return {url: str(path.parent / name) for url, name in mapping.items()}


def ready_assets(folder, evidence, confirmed):
    assets = {item["id"]: folder / item["file"] for item in evidence["evidence"] if item["kind"] == "image"}
    unknown = set(confirmed) - assets.keys()
    if unknown:
        raise Blocked("以下确认素材 ID 不在采集结果中：" + ", ".join(sorted(unknown)))
    if evidence["multiple_skus"]:
        shared_count = sum(not key.startswith("sku-") for key in assets)
        assets = {key: path for key, path in assets.items() if key.startswith("sku-") or key in confirmed}
        if not assets and shared_count:
            spec = evidence.get("sku") or {}
            name = unescape(spec.get("name") or spec.get("specDesc") or "所选规格")
            raise Blocked(f"「{name}」没有可用的独立 SKU 图。已下载 {shared_count} 张共用图；"
                          "请在下方勾选确认属于此规格的图片，再点「继续生成」。")
    if not assets:
        raise Blocked("暂无可用图片。请在商品证据中查看下载结果，补充本地素材映射或重新准备素材。")
    missing = [key for key, path in assets.items() if not path.is_file()]
    if missing:
        raise ValueError("运行目录中缺少素材文件：" + ", ".join(missing))
    return assets


def fact_sources(folder, evidence, assets, transcripts):
    rows = [{**row, "text": unescape(row["text"])} if row["kind"] == "text" else row
            for row in evidence["evidence"] if row["kind"] == "text" or row["id"] in assets]
    if transcripts:
        extra = []
        for index, (key, value) in enumerate(transcripts.items(), 1):
            if key not in assets or not isinstance(value, str) or not value.strip():
                raise Blocked("尺寸转录必须对应当前 SKU 可用的原图 ID，且包含原图上的文字。")
            extra.append({"id": f"transcript.{index}", "kind": "text", "text": value[:1200],
                          "source_image": key, "method": "manual_transcription"})
        agent.save(folder, "01-transcripts.json", extra)
        rows.extend(extra)
    return rows


def render_gallery(folder, plan, analysis, assets, use_image_api):
    gallery = folder / "gallery"
    gallery.mkdir(exist_ok=True)
    lookup = {item["id"]: item for item in analysis["facts"]}
    background = folder / "background.png" if use_image_api else None
    if background and not background.exists():
        image_service.backdrop(assets[plan["cards"][0]["asset"]], background, plan["palette"])
    cards = []
    for index, card in enumerate(plan["cards"], 1):
        name = f"{index:02}-{card['kind']}.jpg"
        artwork = agent.render(card, lookup, assets[card["asset"]], gallery / name, plan["palette"], background)
        cards.append({"kind": card["kind"], "file": "gallery/" + name, "original_asset": card["asset"],
                      "headline": artwork["rendered_text"][0], "claims": artwork["claims"],
                      "copy": artwork["rendered_text"][1:], "artwork": artwork})
    result = {"method": "originals_with_ai_background" if background else "originals_with_layout",
              "layout_version": "ozon-retail-3",
              "background": background.name if background else None, "cards": cards}
    agent.save(folder, "04-generation.json", result)
    write_gallery_preview(folder, cards)
    return result


def write_gallery_preview(folder, cards):
    images = "\n".join(
        f'<a href="{escape(card["file"])}"><img src="{escape(card["file"])}" '
        f'alt="{escape(card["headline"])}"><span>{escape(card["headline"])}</span></a>'
        for card in cards
    )
    html = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TECH-001 俄语套图</title>
<style>
body{{background:#f6f2ea;color:#233d35;font:16px system-ui;margin:24px auto;max-width:1050px;padding:0 16px}}
.gallery{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr));gap:16px}}
a{{color:inherit}}.gallery a{{background:white;border-radius:10px;overflow:hidden;text-decoration:none}}
img{{display:block;width:100%;height:auto}}span{{display:block;padding:10px}}
</style><h1>俄语商品套图</h1>
<p><a href="02-facts.json">事实</a> · <a href="03-plan.json">规划</a> · <a href="04-generation.json">生成记录</a></p>
<div class="gallery">{images}</div></html>"""
    (folder / "index.html").write_text(html, encoding="utf-8")


def review_gallery(folder, generation, analysis, assets, sources, settings):
    path = folder / "05-review.json"
    report = agent.read(path) if path.exists() else {
        "model_checks": {}, "human_review": "pending",
        "reference_comparison": "pending",
        "notes": "视觉模型的意见供人工复核，不能替代真实套图对照与俄语审校。",
    }
    evidence = {row["id"]: row for row in sources}
    facts = {item["id"]: item for item in analysis["facts"]}
    for card in generation["cards"]:
        if card["kind"] in report["model_checks"]:
            continue
        claims = [facts[key] for key in card["claims"]]
        context = {"card": card, "facts": claims, "evidence": [evidence[item["source"]] for item in claims]}
        model_images = {"original": assets[card["original_asset"]], "rendered": folder / card["file"]}
        for item in claims:
            source = evidence[item["source"]]
            source_image = source.get("source_image", source["id"])
            if source_image in assets and source_image != card["original_asset"]:
                model_images[source_image] = assets[source_image]
        result = agent.ask(settings, agent.QA_PROMPT, context, model_images)
        if result.get("verdict") not in ("clear", "review") or not isinstance(result.get("issues"), list):
            raise ValueError("质检模型返回格式无效。")
        if result["issues"]:
            result["verdict"] = "review"
        report["model_checks"][card["kind"]] = result
        agent.save(folder, path.name, report)
    reference = agent.read(folder / "02-reference-analysis.json")
    if reference["status"] == "analyzed" and "reference_observations" not in report:
        cards = {card["kind"]: folder / card["file"] for card in generation["cards"]}
        plan = agent.read(folder / "03-plan.json")
        report["reference_observations"] = agent.ask(
            settings, "Compare only visible elements of the actual images with the applicable reference rules. "
            "The rendering record is authoritative for what text appeared, the crop and axes. "
            "Return JSON {applied:[Chinese strings],gaps:[Chinese strings],fixes:[Chinese strings]} with at most "
            "three short observations per field. Mention the specific card role. Do not require an extra role "
            "if evidence is missing or the plan omitted it. Do not suggest borrowed claims, unrelated icons, "
            "promotions, or unsupported visuals. Do not treat a source crop as a different camera angle.",
            {"reference": plan.get("applied_reference_rules") or reference["design"],
             "generated_cards": generation["cards"], "omitted_roles": list(plan["omitted"])}, cards)
        report["reference_comparison"] = "model_reviewed_human_pending"
        agent.save(folder, path.name, report)


def initialize(folder, input_path, sku_index, reference_dir, use_image_api):
    raw = read_collector(input_path)
    index = sku_index if sku_index is not None else (0 if len(raw["skuList"]) <= 1 else -1)
    brief(raw, index)
    folder = Path(folder).resolve() if folder else default_folder(raw["offerId"])
    folder.mkdir(parents=True, exist_ok=False)
    agent.save(folder, "00-collector.json", raw)
    job = {"schema": 1, "sku_index": index, "offer_id": raw["offerId"],
           "confirmed_assets": [], "max_images": 8, "stages": {stage: "pending" for stage in STAGES},
           "reference_dir": str(reference_dir) if reference_dir else None, "use_image_api": use_image_api}
    agent.save(folder, JOB, job)
    return folder, raw, job


def optional_inputs(folder, job, *, local_map, confirmed, design_notes, transcripts, max_images):
    stages = job["stages"]
    if confirmed is not None and set(confirmed) != set(job["confirmed_assets"]):
        if stages["understand"] == "done":
            raise ValueError("已完成商品理解。若要改变所选 SKU 的素材范围，请创建新运行。")
        job["confirmed_assets"] = sorted(set(confirmed))
    if max_images is not None and max_images != job["max_images"]:
        if stages["understand"] == "done":
            raise ValueError("已完成商品理解。调整素材数量需要新运行。")
        job["max_images"] = max_images
        stages["prepare"] = "pending"
    if local_map:
        if stages["understand"] == "done":
            raise ValueError("已完成商品理解。替换原始素材需要新运行。")
        map_file = folder / "asset-map.json"
        existing = asset_imports(map_file) if map_file.exists() else {}
        local = asset_imports(Path(local_map).resolve())
        agent.save(folder, map_file.name, {**existing, **local})
        stages["prepare"] = "pending"
    if transcripts:
        if stages["understand"] == "done":
            raise ValueError("已完成商品理解。补充证据转录需要新运行。")
        data = agent.read(transcripts)
        if not isinstance(data, dict):
            raise ValueError("证据转录应为图片 ID 到原图文字的 JSON 对象。")
        agent.save(folder, "image-transcripts.json", data)
    if design_notes:
        if stages["plan"] == "done":
            raise ValueError("已完成套图规划。改变设计参考需要新运行。")
        text = Path(design_notes).read_text(encoding="utf-8-sig")
        (folder / "design-notes.txt").write_text(text[:10000], encoding="utf-8")
    agent.save(folder, JOB, job)


def run(*, input_path=None, folder=None, sku_index=None, until="review", local_map=None,
        confirmed=None, design_notes=None, transcripts=None, max_images=None, progress=print,
        reference_dir=None, use_image_api=False):
    if input_path is not None:
        folder, raw, job = initialize(folder, Path(input_path), sku_index, reference_dir, use_image_api)
    else:
        folder = Path(folder).resolve()
        job = agent.read(folder / JOB)
        if (not isinstance(job, dict) or job.get("schema") != 1 or not isinstance(job.get("stages"), dict)
                or set(job["stages"]) != set(STAGES)):
            raise ValueError("运行记录版本或结构不匹配。")
        raw = read_collector(folder / "00-collector.json")
    progress(f"运行目录：{folder}")
    optional_inputs(folder, job, local_map=local_map, confirmed=confirmed, design_notes=design_notes,
                    transcripts=transcripts, max_images=max_images)
    stages = job["stages"]
    for stage in STAGES[:STAGES.index(until) + 1]:
        if stages[stage] == "done":
            continue
        stages[stage] = "running"
        job.pop("last_issue", None)
        agent.save(folder, JOB, job)
        progress(f"开始：{LABELS[stage]}")
        try:
            execute(stage, folder, raw, job)
        except Blocked as error:
            stages[stage] = "blocked"
            job["last_issue"] = str(error)
            agent.save(folder, JOB, job)
            progress(f"待补齐：{error}")
            return folder, False
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            stages[stage] = "failed"
            job["last_issue"] = str(error)
            agent.save(folder, JOB, job)
            progress(f"失败：{error}")
            return folder, False
        stages[stage] = "done"
        agent.save(folder, JOB, job)
        progress(f"完成：{LABELS[stage]}")
    return folder, True


def execute(stage, folder, raw, job):
    if stage == "prepare":
        local = folder / "asset-map.json"
        evidence = agent.collect(raw, job["sku_index"], asset_imports(local if local.exists() else None),
                                 folder, job["max_images"])
        if not any(row["kind"] == "image" for row in evidence["evidence"]):
            raise Blocked("没有下载成功的原图。请查看 01-evidence.json，必要时提供本地素材映射。")
        return
    if stage == "reference":
        cases = references.galleries(job["reference_dir"]) if job["reference_dir"] else []
        if cases:
            report = references.cached_analysis(job["reference_dir"], cases)
            if report is None:
                report = references.analyze(folder, cases, reasoning_settings())
                try:
                    agent.save(Path(job["reference_dir"]), references.CACHE,
                               {"revision": references.revision(cases), "report": report})
                except OSError:
                    pass
            else:
                agent.save(folder, "02-reference-analysis.json", report)
        else:
            agent.save(folder, "02-reference-analysis.json", {"status": "not_provided", "cases": [], "design": {}})
        return
    evidence = agent.read(folder / "01-evidence.json")
    assets = ready_assets(folder, evidence, job["confirmed_assets"])
    transcript_file = folder / "image-transcripts.json"
    sources = fact_sources(folder, evidence, assets, agent.read(transcript_file) if transcript_file.exists() else None)
    if stage == "understand":
        context = {"product": evidence["product"], "selected_sku": evidence["sku"], "evidence": sources}
        proposed = agent.ask(reasoning_settings(), agent.FACT_PROMPT, context, assets)
        analysis = agent.verify_facts(proposed, sources)
        agent.save(folder, "02-facts.json", analysis)
        if not analysis["facts"]:
            raise Blocked("模型没有返回通过证据检查的事实。请查看 02-facts.json 后补充商品资料。")
        return
    analysis = agent.read(folder / "02-facts.json")
    if stage == "plan":
        notes = folder / "design-notes.txt"
        reference = agent.read(folder / "02-reference-analysis.json")
        guide = agent.read(ROOT / "art-direction.json")
        active_references = {case["case"] for case in reference.get("cases", [])}
        style_rules = [rule for rule in guide["rules"]
                       if any(item["case"] in active_references for item in rule["references"])]
        framing_file = folder / "verified-framing.json"
        framing = agent.read(framing_file) if framing_file.is_file() else {}
        context = {"product_identity_context": {"source_title": evidence["product"],
                                                "selected_sku": evidence["sku"]},
                   "facts": analysis["facts"], "assets": [row for row in sources if row["id"] in assets],
                   "reference_design_only": reference["design"],
                   "reference_visual_rules": style_rules,
                   "verified_framing": framing,
                   "additional_design_notes": notes.read_text(encoding="utf-8") if notes.exists() else None}
        settings = reasoning_settings()
        proposed = agent.ask(settings, agent.PLAN_PROMPT, context, assets)
        agent.save(folder, "03-plan-proposed.json", proposed)
        try:
            plan = agent.verify_plan(proposed, analysis["facts"], assets, framing)
        except agent.HeroPlanError as error:
            progress_context = {**context, "repair_reason": str(error),
                                "repair_request": "Return a complete corrected plan. Fix only with the approved "
                                                  "facts, product identity, and SKU images shown here."}
            repaired = agent.ask(settings, agent.PLAN_PROMPT, progress_context, assets)
            agent.save(folder, "03-plan-repaired.json", repaired)
            plan = agent.verify_plan(repaired, analysis["facts"], assets, framing)
        roles = {card["kind"] for card in plan["cards"]}
        plan["applied_reference_rules"] = [rule for rule in style_rules if
                                           (rule["role"] in roles or
                                            rule["role"] == "function and scene" and roles & {"function", "scene"})]
        agent.save(folder, "03-plan.json", plan)
    elif stage == "render":
        render_gallery(folder, agent.read(folder / "03-plan.json"), analysis, assets, job["use_image_api"])
    else:
        review_gallery(folder, agent.read(folder / "04-generation.json"), analysis, assets, sources,
                       reasoning_settings())
