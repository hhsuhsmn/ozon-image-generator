"""OpenAI-compatible image editing for optional shared artwork."""

import base64
import json
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

import agent


def image_key(values):
    if values.get("IMAGE_API_KEY"):
        return values["IMAGE_API_KEY"]
    image_host = urlsplit(values.get("IMAGE_ENDPOINT", "")).hostname
    reasoning_host = urlsplit(values.get("REASONING_ENDPOINT", "")).hostname
    if image_host and image_host == reasoning_host:
        return agent.reasoning_key(values)
    return None


def backdrop(reference, target, palette):
    values = agent.env_values()
    endpoint, model = (values.get(name) for name in ("IMAGE_ENDPOINT", "IMAGE_MODEL"))
    key = image_key(values)
    if not all((endpoint, model, key)):
        raise ValueError("AI 背景需要配置 IMAGE_ENDPOINT、IMAGE_MODEL 和可调用生图的 Key。")
    if not agent.https_url(endpoint):
        raise ValueError("IMAGE_ENDPOINT 需要填写 HTTPS 完整地址。")
    field = values.get("IMAGE_REFERENCE_FIELD", "image[]")
    if field not in ("image[]", "image"):
        raise ValueError("IMAGE_REFERENCE_FIELD 只支持 image[] 或 image。")
    image = base64.b64decode(agent.data_uri(reference).split(",", 1)[1])
    boundary = uuid.uuid4().hex
    prompt = (
        "Create a subtle EMPTY texture for a Russian e-commerce product card. "
        "Use the reference only as a color cue. Do not draw the reference product, other objects, text, "
        f"letters, users, hands, logos, packaging, or reflections of objects. Palette direction: {palette}. "
        "Soft neutral gradients, quiet studio light, clean editorial photography background with an empty center."
    )
    body = bytearray()
    for name, value in (("model", model), ("prompt", prompt)):
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="source.jpg"\r\n'
                "Content-Type: image/jpeg\r\n\r\n".encode())
    body.extend(image + f"\r\n--{boundary}--\r\n".encode())
    request = Request(endpoint, data=bytes(body), headers={"Authorization": "Bearer " + key,
                      "Content-Type": "multipart/form-data; boundary=" + boundary})
    try:
        with build_opener(agent.NoRedirect).open(request, timeout=180) as response:
            payload = response.read(agent.LIMIT + 1)
        if len(payload) > agent.LIMIT:
            raise ValueError("生图结果超过本地大小限制。")
        result = json.loads(payload)["data"][0]["b64_json"]
        agent.open_image(base64.b64decode(result, validate=True)).save(target)
    except HTTPError as error:
        raise ValueError(f"生图接口返回 HTTP {error.code}。") from None
    except (URLError, TimeoutError):
        raise ValueError("生图接口连接失败或超时。") from None
    except (KeyError, IndexError, TypeError, json.JSONDecodeError):
        raise ValueError("生图接口没有返回 data[0].b64_json。") from None
