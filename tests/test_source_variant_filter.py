#!/usr/bin/env python3
"""拒审回放（docs/research/ozon-product-type-and-main-image-moderation-2026-11-28.md）：
003 温控 vs 测温冲突必须拦下；002 无线/外探头证据不足保持未决；
已核实同款在更便宜的不兼容 SKU 存在时仍自动选中。
候选文本取自 run-20261128-084513-248308 图搜轨迹的真实标题与 SKU 字段。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import source_selection as SS

TITLE_003 = ("Электронный уличный термометр с выносным датчиком и креплением, "
             "для окна, измерение температуры зима-лето")
TITLE_002 = ("Термометр уличный электронный с выносным датчиком(крепление датчика "
             "зима/лето), двухэкранный, измеряет температуру и влажность, "
             "электронный гигрометр")


def row(offer_id, title, sku_title, price, sim, moq=1):
    return {"title": title, "sku_title": sku_title, "price": price,
            "similarity": sim, "quantityBegin": moq, "sku_id": offer_id,
            "url": f"https://detail.1688.com/offer/{offer_id}.html"}


OFFERS_003 = [
    row("522068365914", "机械式采暖温控器RTC70地暖温控器电采暖温控器含探头16A 质保2年",
        "RTC70.26 电暖16A", 19.0, 0.987109375),
    row("820425075091", "新款地暖温控器按键款周编程电采暖地暖温控器双温双控16A质保2年",
        "G6.716 电暖16A", 45.0, 0.909274375),
    row("667650814900", "双温双控智能温控器带联动水采暖温度控制面板壁挂炉水地暖面板",
        "双温双控款", 48.0, 0.993359375),
    row("679968961807", "涂鸦智能wifi加热电地暖温控器面板壁挂炉温度调节开关可调",
        "灰-i8-GC", 55.0, 0.956113125),
    row("802074081354", "温控器冰箱温度控制器冰柜控温插座孵化恒温地暖自动数显智能开关",
        "全能三显(探头可换/时温双控/2200W)+防腐探头2米", 55.0, 0.882595, moq=3),
    row("811973051216", "涂鸦手机WiFi智能电地暖温控器水地暖燃气壁挂炉K6可调温TUYA APP",
        "不带WIFI 黑色 3A 水暖/壁挂炉通用", 60.0, 0.7921875),
    row("784294355689", "俄罗斯专用哑光磨砂涂鸦WIFI智能地暖温控器水电暖壁挂炉 俄语APP",
        "O3黑色 WIFI 电暖16A", 92.0, 0.943450625),
    row("743383313149", "WIFI地暖温控器智能手机远程控制涂鸦水电暖壁挂炉质保2年可调温",
        "M4A黑 WIFI 3A壁挂炉GC", 92.0, 0.97556375),
    row("1004237772641", "WIFI/ZIGBEE智能温控阀远程控制散热器调节阀恒温阀暖气片温控阀",
        "Zigbee 款 TRV006", 94.0, 0.906041875),
    row("706711191617", "智能温控器WiFiRF433地暖恒温器支持小度Alexa谷歌助手",
        "R9无线一对一(WiFi款)", 165.0, 0.98274),
]

OFFERS_002 = [
    row("731780503200", "嵌入式数显温湿度计 电子温湿度计 带探头温湿度计 含电池",
        "有线黑色", 3.75, 0.949405625),
    row("691098933555", "目博士电子温湿度计室内家用高精度数显充电款温度湿度表仪器仪表",
        "【智能款】高精度机芯 爆款推荐+送电池", 10.5, 0.95811125),
    row("40481867251", "DC103室内室外温度计湿度计带时钟功能 便携式温湿度计 含探头",
        "", 14.9, 0.89265625),
    row("1052225689781", "室内室外电子温湿度计鱼缸温度计CX201A双温同屏显示",
        "201A", 16.0, 0.930451875, moq=10),
    row("520903925071", "室内室外电子温湿度计鱼缸温度计CX201A双温同屏显示高精度",
        "201A", 16.0, 0.893298125, moq=10),
    row("627555384564", "厂价直销数显温湿度计家用办公司内电子高精度大屏无线/带线工业",
        "TA218B温湿度计", 16.8, 0.987109375),
    row("1080113042", "批发供应电子温湿度计 型号HC520室内室外温湿度计电子数字显示",
        "", 16.8, 0.868875625, moq=50),
    row("716474114213", "跨境胎心仪手持多普勒胎心监护仪家用检测仪胎动医用级便携监测仪",
        "T501【数字屏显】蓝色", 18.5, 0.69716376),
    row("1042738403818", "桑拿汗蒸房挂壁式双金属工艺测温耐高温双表分显木框室内温湿度计",
        "X23CK2929", 34.8, 0.96224875),
    row("619867210821", "特安斯温湿度计 工业LED数显大屏室内温度计大棚湿度计温度湿度表",
        "TA623A（内置探头）", 199.0, 0.90720125),
]


def list_level_detail(offers):
    """详情快照只核实单件价；SKU 身份证据来自图搜 sku_title（真实采集字段）。"""
    snapshots = {}
    for offer in offers:
        offer_id = offer["url"].rsplit("/", 1)[-1].removesuffix(".html")
        snapshots[offer["url"]] = {
            "offer_id": offer_id, "offer_url": offer["url"],
            "fetched_at": "2026-11-28T08:46:00+00:00",
            "parser_version": "fixture-v1", "raw_content": "fixture",
            "status": "ok", "issues": [],
            "skus": [{"sku_id": str(offer["sku_id"]), "sku_specs": {},
                      "purchase_price": offer["price"]}],
        }
    return snapshots


def test_003_temperature_control_vs_measurement_is_blocked(monkeypatch):
    """003：目标是窗式测温仪器，全部候选是温控/恒温控制设备 → 明确不同款。"""
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: pytest.fail("类别冲突不应消耗详情抓取"))

    result = SS.select_source({}, OFFERS_003, ozon_title=TITLE_003)

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "all_different"
    assessments = result["selection_evidence"]["sku_assessments"]
    assert len(assessments) == 9  # 起订 3 件的不参与单件比价
    assert all(a["verdict"] == "different" for a in assessments)
    assert all(a["reasons"][0]["code"] == "function_conflict" for a in assessments)
    assert result["selection_evidence"]["minimum_unresolved"] is False


def test_002_unproved_probe_and_screens_stay_need_confirm(monkeypatch):
    """002：无线/带线歧义、双屏与室外证据缺失 → 未决；内置探头明确冲突。"""
    snapshots = list_level_detail(OFFERS_002)
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: snapshots[url])

    result = SS.select_source({}, OFFERS_002, ozon_title=TITLE_002)

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "same_sku_unconfirmed"
    assert "offer_id" not in result
    evidence = result["selection_evidence"]
    assert evidence["minimum_unresolved"] is True
    by_offer = {a["offer_id"]: a for a in evidence["sku_assessments"]}
    # 最便宜的 ¥3.75 嵌入式款与人工曾改选的 TA218B 都不得自动放行
    assert by_offer["731780503200"]["verdict"] == "insufficient"
    assert by_offer["627555384564"]["verdict"] == "insufficient"
    ta218b_codes = {r["code"] for r in by_offer["627555384564"]["reasons"]}
    assert {"unconfirmed:external_probe", "unconfirmed:dual_screen",
            "unconfirmed:outdoor"} <= ta218b_codes
    assert by_offer["619867210821"]["verdict"] == "different"
    assert by_offer["619867210821"]["reasons"][0]["code"] == \
        "attribute_conflict:external_probe"


def test_confirmed_match_auto_selected_despite_cheaper_incompatible(monkeypatch):
    """已核实同款：更便宜的把手/温控器被排除，正常比价选中同款 SKU。"""
    offers = [
        row("644954951511", "窗户把手50型铝合金窗户执手平开窗把手内外推拉窗拉手7字执手",
            "左执手（铝45克）,黑色", 2.69, 0.70522375),
        OFFERS_003[0],  # RTC70 温控器 ¥19
        row("match", "室内室外电子温湿度计 双屏 外置探头 湿度测量",
            "室外双屏外置探头款", 16.8, 0.95),
    ]
    snapshots = list_level_detail(offers[2:])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: snapshots[url])

    result = SS.select_source({}, offers, ozon_title=TITLE_002)

    assert result["status"] == "selected"
    assert result["offer_id"] == "match"
    assert result["selection_evidence"]["sku_purchase_price_cny"] == 16.8
    assert result["selection_evidence"]["minimum_unresolved"] is False
    raw = result["selection_evidence"]["raw_display_minimum"]
    assert raw["offer_id"] == "644954951511"
    assert raw["verdict"] == "different"
    assert raw["reasons"][0]["code"] == "category_conflict"
    assert raw["price_delta_cny"] == pytest.approx(16.8 - 2.69)