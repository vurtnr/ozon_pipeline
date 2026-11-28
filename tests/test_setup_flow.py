import json
import os
import urllib.error
from io import BytesIO
from pathlib import Path

import pytest

import setup_flow as setup


class Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def test_bailian_connection_uses_qwen_and_returns_safe_result(monkeypatch):
    monkeypatch.setattr(setup, "BAILIAN_API_KEY", "test-key")
    monkeypatch.setattr(setup, "BAILIAN_BASE_URL", "https://model.example/v1")
    seen = {}

    def opener(request, timeout):
        seen["url"] = request.full_url
        seen["authorization"] = request.headers["Authorization"]
        seen["body"] = json.loads(request.data)
        seen["timeout"] = timeout
        return Response({"choices": [{"message": {"content": "OK"}}]})

    assert setup.test_bailian_connection(opener, api_key="test-key") == {"ok": True, "model": "qwen-plus"}
    assert seen == {
        "url": "https://model.example/v1/chat/completions",
        "authorization": "Bearer test-key",
        "body": {
            "model": "qwen-plus",
            "enable_thinking": False,
            "messages": [{"role": "user", "content": "只回复 OK"}],
            "max_tokens": 8,
        },
        "timeout": 15,
    }


def test_bailian_connection_maps_auth_error_without_exposing_key(monkeypatch):
    monkeypatch.setattr(setup, "BAILIAN_API_KEY", "secret-key")

    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "bad", {}, BytesIO(b"secret-key"))

    try:
        setup.test_bailian_connection(opener, api_key="secret-key")
    except setup.SetupError as error:
        message = str(error)
    else:
        raise AssertionError("鉴权失败必须阻止进入选品页")

    assert message == "百炼 API Key 无效，请核对后重试"
    assert "secret-key" not in message

def test_save_bailian_key_preserves_other_configuration(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    monkeypatch.setenv("BAILIAN_API_KEY", "")
    (tmp_path / ".env").write_text("OZON_CLIENT_ID=client\nBAILIAN_API_KEY=old\n", encoding="utf-8")

    setup.save_bailian_key("new-key")

    assert (tmp_path / ".env").read_text(encoding="utf-8") == (
        "OZON_CLIENT_ID=client\nBAILIAN_API_KEY=new-key\n"
    )


_ENV_KEYS = ("BAILIAN_API_KEY", "SEERFAR_API_KEY", "OSS_ACCESS_KEY_ID",
             "OSS_ACCESS_KEY_SECRET", "OSS_BUCKET", "OSS_ENDPOINT", "ALI_1688_AK",
             "OZON_CLIENT_ID", "OZON_API_KEY")


def test_save_integrations_oss_group_partial_update_and_status(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    for key in _ENV_KEYS:
        monkeypatch.setenv(key, "")

    assert setup.integration_status() == {"bailian": False, "seerfar": False,
                                          "oss": False, "ali1688": False, "ozon": False}
    # 提交任一 OSS 键即按组校验：其余三项缺失时拒绝且不写盘
    with pytest.raises(setup.SetupError):
        setup.save_integrations({"OSS_BUCKET": "ozon-pipeline-bucket"})
    assert not (tmp_path / ".env").exists()
    # 内网 Endpoint 拒绝：外链图片需要 bucket 前缀公网地址
    with pytest.raises(setup.SetupError):
        setup.save_integrations({"OSS_ACCESS_KEY_ID": "id", "OSS_ACCESS_KEY_SECRET": "sec",
                                 "OSS_BUCKET": "ozon-pipeline-bucket",
                                 "OSS_ENDPOINT": "oss-cn-hangzhou-internal.aliyuncs.com"})
    assert not (tmp_path / ".env").exists()

    setup.save_integrations({"OSS_ACCESS_KEY_ID": "id", "OSS_ACCESS_KEY_SECRET": "sec",
                             "OSS_BUCKET": "ozon-pipeline-bucket",
                             "OSS_ENDPOINT": "oss-cn-hangzhou.aliyuncs.com",
                             "ALI_1688_AK": "k" * 40})
    assert setup.integration_status() == {"bailian": False, "seerfar": False,
                                          "oss": True, "ali1688": True, "ozon": False}
    # 保存成功后新值对进程立即生效（在跑操作另持自己的快照）
    assert os.environ["OSS_BUCKET"] == "ozon-pipeline-bucket"
    # 部分更新：未提交键沿用已保存值；状态/字段接口不返回任何密钥值
    setup.save_integrations({"OSS_BUCKET": "ozon-pipeline-bucket-2"})
    saved = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "OSS_BUCKET=ozon-pipeline-bucket-2" in saved
    assert "OSS_ENDPOINT=oss-cn-hangzhou.aliyuncs.com" in saved
    fields = setup.configured_fields()
    assert {"OSS_ACCESS_KEY_ID", "OSS_ACCESS_KEY_SECRET", "OSS_BUCKET",
            "OSS_ENDPOINT", "ALI_1688_AK"} <= fields
    assert setup.integration_status(fields)["oss"] is True


def test_save_integrations_verify_bailian_tests_new_key_before_replace(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    monkeypatch.setenv("BAILIAN_API_KEY", "")
    setup.save_integrations({"BAILIAN_API_KEY": "old-key"})

    seen = []

    def reject(api_key=None, opener=None):
        seen.append(api_key)
        raise setup.SetupError("百炼 API Key 无效，请核对后重试")

    monkeypatch.setattr(setup, "test_bailian_connection", reject)
    with pytest.raises(setup.SetupError):
        setup.save_integrations({"BAILIAN_API_KEY": "new-key"}, verify_bailian=True)
    assert seen == ["new-key"]                       # 新 Key 先实测
    assert "BAILIAN_API_KEY=old-key" in (tmp_path / ".env").read_text(encoding="utf-8")
    assert os.environ["BAILIAN_API_KEY"] == "old-key"  # 失败时旧值保留
    setup.save_integrations({"BAILIAN_API_KEY": "old-key"}, verify_bailian=True)
    assert seen == ["new-key"]                       # 重复提交相同 Key 不再触发网络


def test_running_operation_keeps_credentials_until_next_operation(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    monkeypatch.setenv("BAILIAN_API_KEY", "old-key")
    monkeypatch.setenv("ALI_1688_AK", "")

    with setup.config.operation():
        setup.save_integrations({"BAILIAN_API_KEY": "new-key", "ALI_1688_AK": "k" * 40})
        assert setup.config.current("BAILIAN_API_KEY") == "old-key"
        inherited = setup.config.subprocess_env()
        assert inherited["BAILIAN_API_KEY"] == "old-key"
        assert inherited["ALI_1688_AK"] == ""

    with setup.config.operation():
        inherited = setup.config.subprocess_env()
        assert inherited["BAILIAN_API_KEY"] == "new-key"
        assert inherited["ALI_1688_AK"] == "k" * 40
