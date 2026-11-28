"""未配置的非图审集成不能阻止审核台启动，也不能发起无凭据请求。"""
import subprocess
import sys
from pathlib import Path


def test_review_imports_without_unused_integrations_and_fails_before_network():
    script = r'''
import os
import urllib.request
from pathlib import Path
from unittest.mock import patch

root = Path.cwd()
read_text = Path.read_text

def without_env_file(path, *args, **kwargs):
    return '' if path == root / '.env' else read_text(path, *args, **kwargs)

def no_network(*args, **kwargs):
    raise AssertionError('缺少凭据时不应访问网络')

# 仅子进程内的测试配置；不读取真实 .env，不触发任何外部调用。
required = {'BAILIAN_API_KEY': 'test', 'BAILIAN_BASE_URL': 'https://model.example',
            'OZON_CLIENT_ID': 'test', 'OZON_API_KEY': 'test',
            'OSS_ACCESS_KEY_ID': 'test', 'OSS_ACCESS_KEY_SECRET': 'test',
            'OSS_BUCKET': 'test', 'OSS_ENDPOINT': 'oss.example'}
with patch.dict(os.environ, required, clear=True), \
     patch.object(Path, 'read_text', without_env_file), \
     patch.object(urllib.request, 'urlopen', no_network):
    import config
    import review_server
    import image_worker as IW
    import seerfar_client as SF
    assert config.SEERFAR_API_KEY == ''
    assert config.PACKY_IMAGE_API_KEY == config.PACKY_BASE_URL == ''
    IW.BACKEND = 'packy'
    for invoke, expected in ((SF.quota, 'SEERFAR_API_KEY'),
                             (lambda: IW.call_api('p', '/nonexistent.jpg', root / 'unused.png'), 'PACKY')):
        try:
            invoke()
        except RuntimeError as error:
            assert expected in str(error) and '未配置' in str(error)
        else:
            raise AssertionError('未配置的集成不能静默成功')
print('PASS：审核台导入成功；未配置集成在网络和图片读取前拒绝调用')
'''
    result = subprocess.run([sys.executable, '-c', script],
                            cwd=Path(__file__).resolve().parent.parent,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr

def test_config_imports_without_an_env_file(tmp_path):
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        [sys.executable, "-c", "import config; print(config.BAILIAN_API_KEY)"],
        cwd=root,
        env={"PYTHONPATH": str(root), "OZON_RUNTIME_ROOT": str(tmp_path)},
        capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "\n"


def test_first_imaging_worker_uses_default_bailian_endpoint(tmp_path):
    root = Path(__file__).resolve().parent.parent
    (tmp_path / ".env").write_text("BAILIAN_API_KEY=fixture\n", encoding="utf-8")
    script = r'''
import subprocess
import sys
import config

worker = """
import io
import json
from unittest.mock import patch
from content_agent import llm_spec

def reply(request, timeout):
    assert request.full_url == 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
    content = json.dumps({'ozon_title': 'Thermometer'})
    return io.BytesIO(json.dumps({'choices': [{'message': {'content': content}}]}).encode())

with patch('urllib.request.urlopen', reply):
    assert llm_spec('thermometer', '供应商标题', {'pathRu': 'Термометры'})['ozon_title'] == 'Thermometer'
"""

with config.operation():
    sys.exit(subprocess.run([sys.executable, '-c', worker], env=config.subprocess_env()).returncode)
'''
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=root,
        env={"OZON_RUNTIME_ROOT": str(tmp_path)}, capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr
