"""OpenAI-compatible chat client. Stdlib only. Never prints the API key."""

import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request

from insung import InsungError

DEFAULT_BASE = "https://openrouter.ai/api/v1"


def _env(name):
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _pick(explicit, env_name):
    if explicit is not None:
        text = str(explicit).strip()
        if text:
            return text
    return _env(env_name)


def _is_loopback(base):
    host = (urllib.parse.urlparse(base).hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1")


def _temperature(explicit):
    raw = explicit if explicit is not None else _env("INSUNG_TEMPERATURE")
    if raw is None:
        return 0.7
    try:
        return float(raw)
    except (TypeError, ValueError):
        raise InsungError("INSUNG_TEMPERATURE 값이 잘못되었습니다.")


def _timeout(explicit):
    raw = explicit if explicit is not None else _env("INSUNG_TIMEOUT")
    if raw is None:
        return 60.0
    try:
        number = float(raw)
    except (TypeError, ValueError):
        raise InsungError("INSUNG_TIMEOUT 값이 잘못되었습니다.")
    if number <= 0:
        raise InsungError("INSUNG_TIMEOUT 값이 잘못되었습니다.")
    return number


def _urllib(url, payload, headers, timeout):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:
        try:
            exc.read()
        except Exception:
            pass
        raise InsungError("모델 서버가 오류를 반환했습니다 (HTTP %s)." % exc.code)
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise InsungError("모델 서버 응답 시간이 초과되었습니다.")
        raise InsungError("모델 서버에 연결하지 못했습니다.")


def chat(system, user, base=None, api_key=None, model=None, temperature=None, timeout=None, transport=None):
    """Return assistant text. transport(url, payload, headers, timeout) -> (status, bytes)."""
    resolved_base = (_pick(base, "INSUNG_API_BASE") or DEFAULT_BASE).rstrip("/")
    resolved_key = _pick(api_key, "INSUNG_API_KEY")
    resolved_model = _pick(model, "INSUNG_MODEL")
    resolved_temperature = _temperature(temperature)
    resolved_timeout = _timeout(timeout)
    missing = []
    if not resolved_model:
        missing.append("INSUNG_MODEL")
    # shortcut: loopback may omit the key (Ollama); other hosts require INSUNG_API_KEY.
    if not resolved_key and not _is_loopback(resolved_base):
        missing.append("INSUNG_API_KEY")
    if missing:
        raise InsungError("설정이 없습니다: %s" % ", ".join(missing))
    payload = {
        "model": resolved_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": resolved_temperature,
    }
    headers = {"Content-Type": "application/json"}
    if resolved_key:
        headers["Authorization"] = "Bearer " + resolved_key
    url = resolved_base + "/chat/completions"
    try:
        if transport is not None:
            status, raw = transport(url, payload, headers, resolved_timeout)
        else:
            status, raw = _urllib(url, payload, headers, resolved_timeout)
    except InsungError:
        raise
    except (TimeoutError, socket.timeout):
        raise InsungError("모델 서버 응답 시간이 초과되었습니다.")
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise InsungError("모델 서버 응답 시간이 초과되었습니다.")
        raise InsungError("모델 서버에 연결하지 못했습니다.")
    except OSError:
        raise InsungError("모델 서버에 연결하지 못했습니다.")
    if status >= 400:
        raise InsungError("모델 서버가 오류를 반환했습니다 (HTTP %s)." % status)
    try:
        decoded = raw.decode("utf-8")
        parsed = json.loads(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        raise InsungError("모델 응답을 해석하지 못했습니다.")
    if not isinstance(parsed, dict):
        raise InsungError("모델 응답을 해석하지 못했습니다.")
    choices = parsed.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise InsungError("모델 응답을 해석하지 못했습니다.")
    message = choices[0].get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise InsungError("모델 응답이 비어 있습니다.")
    return content.strip()
