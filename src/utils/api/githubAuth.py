# -*- coding: utf-8 -*-
"""
Copyright (C) 2026 BookBanana
This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <http://www.gnu.org/licenses/>.

GitHub 登录：设备码流程（8 位验证码）。

不再支持 GitHub App 的 OAuth 回跳和自定义 App
------------------------------------------------
登录只认随启动器分发的内置 client_id，不再读取 BML/githubApp.json，用户
不需要自己建 App、配回调地址或填 secret。登录固定走 `authorize_device()`：
浏览器打开 GitHub 设备验证页，界面上显示 8 位验证码，用户输入后启动器轮询
token。

设备码流程不需要回环端口和 client_secret，只需要内置 client_id；这就是它
比网页回跳更省心的原因。
"""

import base64
import logging
import threading
import time

from PySide6.QtCore import QCoreApplication, QObject, Qt, QUrl, Signal, Slot

from . import secretbox
__all__ = [
    "TOKEN_ENDPOINT", "DEVICE_CODE_ENDPOINT", "DEVICE_VERIFY_URL",
    "NETWORK_ERROR_HINT",
    "load_app_config", "refresh_access_token", "request_device_code",
    "authorize_device", "expires_at_from", "needs_refresh",
    "open_in_browser",
]

TOKEN_ENDPOINT = "https://github.com/login/oauth/access_token"
DEVICE_CODE_ENDPOINT = "https://github.com/login/device/code"
DEVICE_VERIFY_URL = "https://github.com/login/device"

DEFAULT_SCOPE = "read:user"

DEFAULT_TIMEOUT = 180

BUILTIN_CLIENT_ID = "Iv23lihqub0l2I1s17LI"

BUILTIN_CLIENT_SECRET = ""

try:
    from src.utils.env import CLIENT_SECRET as _LOCAL_CLIENT_SECRET
except Exception:            # 文件不存在 / 字段没写，都走「没有本机凭据」这条路
    _LOCAL_CLIENT_SECRET = ""


_SEALED_CLIENT_SECRET = "sbBKvu8jlhK3GkbbLqPA0NiXyW8+SSLnj1EN3ifgCkK0oxreB5O6NtAMiW+qhgvdkxiwo7IekaWvePTatftZYGEMjRL79DQNRJvoG7NVaLOcKHxY"

# 第一段素材（base64）。长度跟另外两段一样，免得「哪段短哪段假」
_SB_A = "deMfAH3RGh8bXI0fKg+JN4MJ"

# 派生结果缓存：PBKDF2 十二万轮，每次启动只该算一次，别在登录路径上反复烧
_SB_MATERIAL_CACHE = None


def _sb_key_material():
    """把散在三处的素材拼成 32 字节密钥；拼不出来返回 b""（不抛）。

    顺序是 A → B → C，跟 scripts/seal_secret.py 里完全一致 —— 顺序错了
    密钥就不是同一把，密文解不开（tag 校验失败），表现成「解出来是空串」。
    """
    global _SB_MATERIAL_CACHE
    if _SB_MATERIAL_CACHE is not None:
        return _SB_MATERIAL_CACHE
    try:
        _SB_MATERIAL_CACHE = secretbox.derive_key(
            base64.b64decode(_SB_A),
            base64.b64decode(secretbox._SB_B),
            base64.b64decode("mTVmSzPtW3vsN6WJN00SUYfj"),      # 第三段
            salt=secretbox._SB_SALT,
        )
    except Exception:
        return b""
    return _SB_MATERIAL_CACHE


def _sealed_secret():
    """解出随二进制分发的 client_secret；解不出来一律返回空串。

    解不开的现实原因只有一个：改了源码里的常量却没重跑
    scripts/seal_secret.py（或只换了三段素材里的某几段）。这时 client_id
    照常可用，登录会在 GitHub 那侧报 incorrect_client_credentials ——
    面板上已有中文解释，所以这里不报错、只留一条 debug 级日志。
    """
    if not _SEALED_CLIENT_SECRET:
        return ""
    key = _sb_key_material()
    plain = secretbox.open_sealed(_SEALED_CLIENT_SECRET, key) if key else None
    if plain is None:
        # 用 debug 而不是 error：这是构建期的问题，不该打扰用户
        logging.getLogger(__name__).debug(
            "内置凭据解不开（构建时可能没跑 seal 脚本）")
        return ""
    try:
        return plain.decode("utf-8").strip()
    except Exception:
        return ""



# ───────────────────── Github App 凭据 ─────────────────────

def load_app_config():
    """取内置 App 凭据，返回 (client_id, client_secret, 错误文案)。

    自定义 App 已不再支持：登录只认随启动器分发的 client_id。secret 只作为
    optional 的增强来源，没有 secret 时 OAuth / 设备码流程仍可尝试。
    """
    client_id = str(BUILTIN_CLIENT_ID or "").strip()
    if not client_id:
        return None, None, "内置 GitHub App 未配置"
    secret = str(BUILTIN_CLIENT_SECRET or "").strip()
    if not secret:
        secret = str(_LOCAL_CLIENT_SECRET or "").strip()
    if not secret:
        secret = _sealed_secret()
    return client_id, (secret or None), None


# ───────────────────── 打开系统浏览器 ─────────────────────

class _BrowserBridge(QObject):
    """住在 GUI 线程上的「打开浏览器」代理。

    QDesktopServices 是 GUI 线程的活，而授权流程本身跑在后台线程（它要阻塞
    等回调）。所以后台线程不直接调它，而是把请求发给这个代理、再等回话。
    """

    requested = Signal(str)

    def __init__(self):
        super().__init__()
        self._done = threading.Event()
        self._ok = False
        self.requested.connect(self._on_requested, Qt.QueuedConnection)

    @Slot(str)
    def _on_requested(self, url):
        try:
            self._ok = _open_url_now(url)
        finally:
            self._done.set()

    def open(self, url, timeout=15.0):
        """子线程调用：请主线程打开，阻塞到它给结果为止。"""
        self._done.clear()
        self.requested.emit(url)
        if not self._done.wait(timeout):
            # 主线程没有事件循环（或卡住了）—— 当作没打开，让调用方给出兜底
            return False
        return self._ok


_BRIDGE = None
_BRIDGE_LOCK = threading.Lock()


def _open_url_now(url):
    """真正调用 QDesktopServices 的那一行（必须在 GUI 线程）。"""
    try:
        from PySide6.QtGui import QDesktopServices
        return bool(QDesktopServices.openUrl(QUrl(url)))
    except Exception:
        return False


def open_in_browser(url, timeout=15.0):
    """用系统浏览器打开 URL，返回是否成功派发。"""
    app = QCoreApplication.instance()
    if app is None:
        # 没有 Qt 应用（纯脚本里）就不存在线程问题，就地调用即可
        return _open_url_now(url)
    global _BRIDGE
    with _BRIDGE_LOCK:
        if _BRIDGE is None:
            _BRIDGE = _BrowserBridge()
        if _BRIDGE.thread() is not app.thread():
            _BRIDGE.moveToThread(app.thread())
        bridge = _BRIDGE
    return bridge.open(url, timeout=timeout)



def expires_at_from(now, expires_in):
    """把「还有多少秒过期」换算成绝对时间戳（epoch 秒）。

    存绝对值而不是 GitHub 给的秒数：settings.json 是长期文件，相对秒数一重启
    就失去意义（过两天再打开，「还有 28800 秒」到底是当初的 8 小时还是现在的，
    没人算得清）。
    `expires_in` 缺失或不是正数时返回 None —— 那是「这块 token 不过期」
    （App 没勾「Expire user authorization tokens」），不是「已经过期」。
    """
    try:
        seconds = int(expires_in)
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return None
    return int(now) + seconds


def needs_refresh(expires_at, now, skew=60):
    """这块 access token 是不是该刷新了。

    expires_at 为 None（没有过期时间）时永远 False。
    skew=60 是提前量：一次请求要排队、发出去、GitHub 处理、HTTP 往返回来，
    卡在 expires_at 前最后一秒刷新等于拿一个「出门时还没过期」的 token 去
    撞 401。宁可早一分钟换，也别让用户在一次点击里看到莫名的失败。
    时间戳看不懂（存坏了 / 老格式）时按「不需要刷新」处理，让请求自己去撞
    401 —— 那条路上还有一次「刷新后重试」，不会白丢授权包。
    """
    if expires_at is None:
        return False
    try:
        return float(now) >= float(expires_at) - float(skew)
    except (TypeError, ValueError):
        return False


# ───────────────────── 换 token ─────────────────────

NETWORK_ERROR_HINT = "网络出错"

_BLOCKED_HINT = (NETWORK_ERROR_HINT + "：token 端点返回 404（被网络或代理挡了），"
                 "请检查系统代理 / 加速器，或换个网络后重试")

_OAUTH_ERRORS = {
    "bad_verification_code": "授权码无效或已过期，请重新登录",
    "incorrect_client_credentials":
        "内置 GitHub App 凭据无效，请更新启动器后重试",
    "redirect_uri_mismatch":
        "当前 GitHub App 不支持网页回跳授权，正在尝试 8 位验证码",
    "unsupported_grant_type": "GitHub 不接受这次换取 token 的请求",
    "access_denied": "授权被拒绝（在授权页点了取消）",
    "device_flow_disabled":
        "当前 GitHub App 没有开启设备码验证（Device Flow），请在 App 设置里启用后重试",
    "unverified_user_email": "GitHub 账号还没验证邮箱",
    "bad_refresh_token": "登录已失效，请重新登录",
}


def _http_oauth_error(payload):
    """把 _post_token 的 HTTP 错误 payload 变成中文。"""
    try:
        status, body = payload
    except (TypeError, ValueError):
        return f"HTTP {payload}"
    if isinstance(body, dict) and body.get("error"):
        return _explain_oauth_error(body.get("error"),
                                    body.get("error_description"))
    return f"GitHub 拒绝了请求（HTTP {status}）"


def _explain_oauth_error(error, description=""):
    """把 GitHub 的 error/error_description 变成一句中文。"""
    key = (error or "").strip().lower()
    desc = (description or "").strip()
    zh = _OAUTH_ERRORS.get(key)
    if zh:
        return f"{zh}（{desc}）" if desc else zh
    if key:
        return f"GitHub 返回错误 {key}" + (f"：{desc}" if desc else "")
    return desc or "GitHub 没有给出原因"


def _post_token(data, session, timeout, endpoint=TOKEN_ENDPOINT):
    """POST 一次 GitHub token/device 端点，返回 (kind, payload)。

    换 token、刷新 token、设备码申请和轮询打的是同一套表单 + JSON 错误，
    差别只在 URL 和请求体，所以请求本身收在一处。失败分四种，中文话术由
    调用方按 kind 拼：

        "ok"       payload 是响应 body（dict）
        "net"      payload 是异常对象（连不上 / 超时 / SSL）
        "http"     payload 是状态码（非 200）
        "blocked"  payload 是 404：这个端点被网络/代理挡了
        "json"     payload 是 None（200 但不是 JSON：多半被代理或加速器拦了）

    session 传 githubAPI 那个 session：它已经配好系统代理和合并后的 CA
    bundle（加速器把根证书装进 Windows 证书库，裸 requests 会误报 SSL 失败）。
    """
    headers = {"Accept": "application/json"}
    try:
        if session is not None:
            resp = session.post(endpoint, data=data,
                                headers=headers, timeout=timeout)
        else:
            import requests
            resp = requests.post(endpoint, data=data,
                                 headers=headers, timeout=timeout)
    except Exception as e:
        return "net", e
    if resp.status_code == 404:
        # 见上面 "blocked" 那一行：我们的请求体没问题，是这条路被挡了
        return "blocked", resp.status_code
    if resp.status_code != 200:
        # GitHub 对 device_flow_disabled 这类错误返回 400 + JSON body，不能只报状态码
        try:
            body = resp.json()
        except Exception:
            body = None
        return "http", (resp.status_code, body)
    try:
        return "ok", resp.json()
    except Exception:
        return "json", None


def _blob_from_body(body, now=None):
    """把 GitHub 的换 token 响应整理成授权包。

    refresh 与 expires_at 一律走这里，形状就不会两处漂移 —— 而这份形状是
    要原样加密进 settings 的，漂一次就是「存下来的东西读不回来」。

    expires_in 缺失时 expires_at 是 None（App 没勾「Expire user authorization
    tokens」→ 这块 token 不过期），needs_refresh 见到 None 就当「不用刷新」，
    不会每来一个请求就白刷一次。
    """
    now = time.time() if now is None else now
    return {
        "access": body.get("access_token") or None,
        "refresh": body.get("refresh_token") or None,
        "refreshed_at": int(now),
        "expires_at": expires_at_from(now, body.get("expires_in")),
        "refresh_expires_at":
            expires_at_from(now, body.get("refresh_token_expires_in")),
        "scope": body.get("scope") or "",
        "token_type": body.get("token_type") or "bearer",
    }


def refresh_access_token(client_id, refresh_token, client_secret=None,
                         session=None, timeout=30):
    """用 refresh_token 换一块新的授权包，返回 (ok, 中文原因, blob)。

    响应形状与设备码换 token 一模一样，所以两处共用 _blob_from_body。

    **单次使用 + 轮换**：成功拿到的 refresh_token 是新的，旧的当场作废。
    调用方必须把返回的整块存下来 —— 拿旧的那份再试一次只会得到
    bad_refresh_token，那时就真的只能重登了。

    客户端身份：我们走的是内置 App 的 public client（桌面端不放 secret），
    所以默认**不带 client_secret**。GitHub
    文档说这个端点「可以」带 client_secret（confidential client 必带）；
    没配置就不带 —— 实测 public client 不带 secret 也能换（这一条要真连上
    GitHub 才能确认，纯本地自测只验到请求体形状）。万一哪天这个 App 被要求
    带 secret 而我们没配，这里会返回 bad_refresh_token；那时的退路是**不勾**
    「Expire user authorization tokens」，退回不过期的 access token（见模块
    顶部说明）。
    """
    if not refresh_token:
        # 老格式（只存过一个裸 token）或 App 没勾过期：手里没有续期凭据
        return False, "没有可用的 refresh_token，请重新登录", None
    data = {
        "client_id": client_id,
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }
    if client_secret:
        data["client_secret"] = client_secret
    kind, payload = _post_token(data, session, timeout)
    if kind == "net":
        return False, f"刷新 token 时{NETWORK_ERROR_HINT}：{payload}", None
    if kind == "blocked":
        return False, _BLOCKED_HINT, None
    if kind == "http":
        return False, f"GitHub 拒绝了这次刷新 token 的请求：{_http_oauth_error(payload)}", None
    if kind == "json":
        return False, "GitHub 返回的不是 JSON（可能被代理或加速器拦了）", None
    blob = _blob_from_body(payload)
    if blob["access"]:
        return True, "", blob
    return False, _explain_oauth_error(payload.get("error"),
                                       payload.get("error_description")), None


def request_device_code(client_id, scope=DEFAULT_SCOPE, session=None, timeout=30):
    """申请设备码，返回 (ok, 中文原因, body)。body 里有 user_code / device_code。"""
    data = {"client_id": client_id, "scope": scope}
    kind, payload = _post_token(data, session, timeout,
                                endpoint=DEVICE_CODE_ENDPOINT)
    if kind == "net":
        return False, f"申请验证码时{NETWORK_ERROR_HINT}：{payload}", None
    if kind == "blocked":
        return False, _BLOCKED_HINT, None
    if kind == "http":
        return False, f"GitHub 拒绝了申请验证码的请求：{_http_oauth_error(payload)}", None
    if kind == "json":
        return False, "GitHub 返回的不是 JSON（可能被代理或加速器拦了）", None
    if payload.get("error"):
        return False, _explain_oauth_error(payload.get("error"),
                                           payload.get("error_description")), None
    if not payload.get("device_code") or not payload.get("user_code"):
        return False, "GitHub 没有返回设备码", None
    return True, "", payload


def authorize_device(scope=DEFAULT_SCOPE, timeout=DEFAULT_TIMEOUT, cancel=None,
                     open_url=None, session=None, on_code=None):
    """设备码授权（8 位验证码），返回 (ok, message, blob)。

    on_code(user_code, verification_uri) 会在拿到码后立刻调用；UI 必须在
    主线程把它显示出来，因为轮询期间用户要照着输入。
    """
    client_id, _secret, err = load_app_config()
    if err:
        return False, err, None

    ok, message, data = request_device_code(client_id, scope, session=session)
    if not ok:
        return False, message, None

    user_code = str(data.get("user_code") or "")
    verification_uri = str(data.get("verification_uri") or DEVICE_VERIFY_URL)
    expires_in = int(data.get("expires_in") or 900)
    interval = max(1, int(data.get("interval") or 5))

    if on_code is not None:
        try:
            on_code(user_code, verification_uri)
        except Exception:
            pass

    # 先把验证码交给 UI，让浮层有机会先画出来，再弹浏览器。
    if cancel is not None:
        if cancel.wait(1.0):
            return False, "已取消授权", None
    else:
        time.sleep(1.0)

    opener = open_url or open_in_browser
    try:
        opened = bool(opener(verification_uri))
    except Exception:
        opened = False
    if not opened:
        return False, ("打不开系统浏览器，请手动打开 "
                       f"{verification_uri} 并输入验证码 {user_code}"), None

    deadline = time.time() + expires_in
    while time.time() < deadline:
        if cancel is not None:
            if cancel.wait(interval):
                return False, "已取消授权", None
        else:
            time.sleep(interval)

        poll = {
            "client_id": client_id,
            "device_code": data.get("device_code"),
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        }
        kind, payload = _post_token(poll, session, 30)
        if kind == "net":
            return False, f"等待验证时{NETWORK_ERROR_HINT}：{payload}", None
        if kind == "blocked":
            return False, _BLOCKED_HINT, None
        if kind == "http":
            return False, f"GitHub 拒绝了验证请求：{_http_oauth_error(payload)}", None
        if kind == "json":
            return False, "GitHub 返回的不是 JSON（可能被代理或加速器拦了）", None

        if payload.get("access_token"):
            return True, "", _blob_from_body(payload)
        error = (payload.get("error") or "").strip().lower()
        if error == "authorization_pending":
            continue
        if error == "slow_down":
            interval += 5
            continue
        if error == "expired_token":
            return False, "验证码已过期，请重新登录", None
        if error == "access_denied":
            return False, "授权被拒绝（在验证页点了取消）", None
        return False, _explain_oauth_error(error,
                                           payload.get("error_description")), None
    return False, "验证码已过期，请重新登录", None
