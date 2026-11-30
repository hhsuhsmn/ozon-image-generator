"""Validate and inspect the supplied 1688 collector format."""

import json
import re
from urllib.parse import urlsplit


def read_collector(path):
    with path.open(encoding="utf-8-sig") as stream:
        data = json.load(stream)
    if not isinstance(data, dict):
        raise ValueError("采集 JSON 的根节点应为对象。")
    source = urlsplit(data.get("sourceUrl") or "")
    match = re.fullmatch(r"/offer/(\d+)\.html", source.path)
    if source.scheme != "https" or source.netloc != "detail.1688.com" or not match:
        raise ValueError("sourceUrl 应指向实际的 1688 商品详情页。")
    offer_id = data.get("offerId")
    if offer_id is not None and str(offer_id) != match[1]:
        raise ValueError("采集记录的 offerId 与商品链接不一致。")
    data["offerId"] = match[1]
    title = data.get("productName") or data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("采集记录缺少商品标题。")
    data["productName"] = title
    for key in ("skuList", "images", "detailImages"):
        if data.get(key) is None:
            data[key] = []
        if not isinstance(data[key], list):
            raise ValueError(f"{key} 应为数组。")
    if any(not isinstance(sku, dict) for sku in data["skuList"]):
        raise ValueError("SKU 列表包含格式无效的条目。")
    return data


def brief(data, sku_index):
    skus = data["skuList"]
    if skus and not 0 <= sku_index < len(skus):
        raise ValueError("请先选择实际处理的 SKU。")
    sku = skus[sku_index] if skus else None
    sku_fields = ("_skuId", "specId", "name", "specDesc", "_skuImage")
    return {
        "sourceUrl": data["sourceUrl"],
        "offerId": data["offerId"],
        "productName": data["productName"],
        "collectedAt": data.get("collectedAt"),
        "selectedSku": {key: sku[key] for key in sku_fields if key in sku} if sku is not None else None,
        "description": data.get("description"),
        "attributes": data.get("attributes"),
        "images": data["images"],
        "detailImages": data["detailImages"],
        "packageData": {
            "product": {key: data[key] for key in ("packageSize", "packageDimensions") if key in data},
            "selectedSku": {key: sku[key] for key in ("packageSize", "_dimensions") if key in sku} if sku else {},
        },
    }
