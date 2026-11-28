"""类目接口拒绝时保留可诊断原因和已保存内容，不绕过上架校验。"""
from html.parser import HTMLParser

import pytest

import listing_edit as LE
import listing_form as LF
import ozon_client as OC
import pipeline as P
import review_server as RS
from test_listing_edit import env, _edits, _approval


@pytest.mark.parametrize('error,expected', [
    (OC.OzonAPIError('Ozon /v1/description-category/attribute → HTTP 403，错误码 7：API 访问已停用'), 'HTTP 403'),
    (RuntimeError('private upstream response'), '未能读取 Ozon 类目属性'),
])
def test_editor_denial_is_actionable_and_cannot_approve_without_definitions(env, monkeypatch, error, expected):
    def denied(*args):
        raise error
    monkeypatch.setattr(OC, 'get_attributes', denied)
    response = RS.editor_data(1)
    assert expected in response['attr_error']
    assert 'private' not in response['attr_error']
    result = LE.save(1, _edits(), **_approval(env))
    assert expected in result
    with P.conn() as c:
        assert c.execute('SELECT state FROM products WHERE id=1').fetchone()[0] == 'review_pending'


def test_unknown_category_support_keeps_feature_sections_visible_but_disabled():
    class Controls(HTMLParser):
        def __init__(self):
            super().__init__()
            self.fields = {}
        def handle_starttag(self, tag, attributes):
            values = dict(attributes)
            if values.get('id'):
                self.fields[values['id']] = values
    page = Controls()
    page.feed(LF.render(1, {}, {}, '厨房秤'))
    for name in ('tag-field', 'rich-field', 'more-attrs'):
        assert 'hidden' not in page.fields[name], '未知类目支持情况不能看起来像功能被删除'
    for name in ('hashtags', 'rich-content', 'enqueue'):
        assert 'disabled' in page.fields[name], '未读取类目规则时不能生成、编辑或批准未知属性'
