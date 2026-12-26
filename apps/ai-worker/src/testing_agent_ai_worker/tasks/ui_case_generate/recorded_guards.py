"""Shared recording and repair safety rules."""

from urllib.parse import urlsplit

HIGH_RISK = (
    r"批量删除|全部删除|删除全部|清空|注销|支付|付款|转账|发(?:送)?(?:短信|邮件)|全局权限|"
    r"bulk.?delete|delete.?bulk|delete.?all|clear.?all|deactivate|pay(?:ments?)?\b|send.?(?:sms|email)|global.?permissions"
)
MUTATION = (
    r"新增|创建|新建|保存|提交|确认|确定|删除|移除|修改|编辑|更新|发布|导入|上传|启用|禁用|"
    r"create|add\b|save|submit|confirm|delete|remove|edit|update|publish|upload|import|enable|disable"
)
LOGIN = r"登录|登陆|sign.?in|log.?in"


class Blocked(Exception):
    def __init__(self, category: str, reason: str):
        super().__init__(reason)
        self.category = category
        self.reason = reason


class BrowserUnavailable(Exception):
    """Safe user-facing browser failure independent of server/website output."""


def origin_of(raw: str) -> str:
    try:
        url = urlsplit(raw)
        default = {"http": 80, "https": 443}.get(url.scheme)
        port = url.port
    except ValueError:
        raise BrowserUnavailable("测试环境 URL 不合法") from None
    if default is None or not url.hostname or url.username is not None or url.password is not None:
        raise BrowserUnavailable("测试环境 URL 不合法")
    host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
    suffix = f":{port}" if port is not None and port != default else ""
    return f"{url.scheme}://{host}{suffix}"
