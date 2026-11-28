"""Ozon v0.3 富内容：确定性图文布局与保存/导入共用的基础校验。

官方格式：https://st.ozone.ru/s3/artifact/schema.json
本地不替代 Ozon 的完整 Schema、媒体下载与商品审核。
"""
import ipaddress
import json
from urllib.parse import urlsplit

ATTRIBUTE_ID = 11254


def build(sections: list[dict], image_urls: list[str]) -> dict:
    """文字由模型提供；图片仅由本商品实际 slot 文件映射，绝不让模型造 URL。"""
    if not image_urls:
        raise ValueError("没有可用于富内容的商品图片")
    content = []
    for index, section in enumerate(sections):
        block = {"title": {"content": [section["title"]]},
                 "text": {"content": section["paragraphs"]}}
        if index < len(image_urls):
            url = image_urls[index]
            block["img"] = {"src": url, "srcMobile": url}
            content.append({"widgetName": "raShowcase", "type": "billboard", "blocks": [block]})
        else:
            content.append({"widgetName": "raTextBlock", **block})
    result = {"version": 0.3, "content": content}
    parse(json.dumps(result, ensure_ascii=False))
    return result


def parse(raw: str) -> dict:
    """接受可编辑官方 JSON；检查根结构、v0.3 图文段与图片直链，不重写用户内容。"""
    def invalid_constant(_):
        raise ValueError("富内容 JSON 不能含 NaN 或 Infinity")

    try:
        result = json.loads(raw, parse_constant=invalid_constant)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError("富内容不是有效 JSON，请核对后保存") from exc
    if (not isinstance(result, dict) or result.get("version") != 0.3
            or not isinstance(result.get("content"), list) or not result["content"]):
        raise ValueError("富内容需包含 version: 0.3 和非空 content 数组")

    def check_text(value):
        if not isinstance(value, dict):
            raise ValueError("v0.3 富内容标题和正文须为文本对象，不能直接填字符串")
        if "content" in value:
            if not isinstance(value["content"], list) or not all(isinstance(x, str) for x in value["content"]):
                raise ValueError("富内容的文本 content 须为字符串数组")
        elif not isinstance(value.get("items"), list):
            raise ValueError("富内容文本须包含 content 或 items 数组")

    def check_image(image):
        if not isinstance(image, dict):
            raise ValueError("富内容图片须包含 src 和 srcMobile")
        for key in ("src", "srcMobile"):
            raw_url = image.get(key)
            if not isinstance(raw_url, str):
                raise ValueError("富内容图片须同时填写 src 和 srcMobile")
            try:
                url = urlsplit(raw_url)
                host = url.hostname or ""
                if (url.scheme not in ("http", "https") or not host or url.username or url.password
                        or host == "localhost" or host.endswith((".localhost", ".local"))
                        or not url.path.lower().endswith((".jpe", ".jpeg", ".jpg", ".png"))):
                    raise ValueError
                try:
                    public = ipaddress.ip_address(host).is_global
                except ValueError:
                    public = True
                if not public:
                    raise ValueError
            except ValueError as exc:
                raise ValueError("富内容图片须为公网 JPG/PNG 直链，不能使用本机路径或需登录的链接") from exc

    for widget in result["content"]:
        if not isinstance(widget, dict) or not isinstance(widget.get("widgetName"), str):
            raise ValueError("富内容每一段须包含 widgetName")
        if widget["widgetName"] == "raShowcase":
            blocks = widget.get("blocks")
            if not isinstance(blocks, list) or not blocks:
                raise ValueError("富内容图文段须包含非空 blocks 数组")
            if widget.get("type") not in ("billboard", "chess", "tileM", "tileL", "tileXL", "tileSecondary"):
                raise ValueError("富内容图文段须指定官方布局 type")
            for block in blocks:
                if not isinstance(block, dict):
                    raise ValueError("富内容图文段格式无效")
                check_image(block.get("img"))
                for key in ("title", "text"):
                    if key in block:
                        check_text(block[key])
        elif widget["widgetName"] == "raTextBlock":
            for key in ("title", "text"):
                if key in widget:
                    check_text(widget[key])
    return result
