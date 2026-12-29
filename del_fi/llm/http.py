"""A small JSON client for the model servers on this machine.

Both engines speak plain HTTP on localhost, so the standard library does.
"""

import json
import socket
import urllib.error
import urllib.request
from collections.abc import Iterator

# Model servers are on this machine or the LAN: never through a web proxy.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LLMError(Exception):
    """The model could not answer. kind: 'unavailable', 'timeout', 'missing' or 'error'."""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(detail or kind)
        self.kind = kind


def base_url(host: str, default_port: int) -> str:
    """'localhost', 'pi.local:11434' or a URL -> 'http://host:port'."""
    host = str(host).strip().rstrip("/")
    if "://" not in host:
        host = f"http://{host}"
    scheme, _, rest = host.partition("://")
    place = rest.split("/", 1)
    if ":" not in place[0].rpartition("]")[2] and scheme == "http":
        place[0] += f":{default_port}"
    return f"{scheme}://{'/'.join(place)}"


def _open(url: str, body: dict | None, timeout: float):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    try:
        return _opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as e:
        detail = e.read(2000).decode("utf-8", "replace")
        try:
            error = json.loads(detail).get("error", detail)
            detail = error.get("message", detail) if isinstance(error, dict) else str(error)
        except (ValueError, AttributeError):
            pass
        raise LLMError("missing" if e.code == 404 else "error", detail.strip()[:300]) from e
    except (TimeoutError, socket.timeout) as e:
        raise LLMError("timeout", f"no answer in {timeout:.0f}s") from e
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise LLMError("timeout", f"no answer in {timeout:.0f}s") from e
        raise LLMError("unavailable", str(reason)) from e


def request_json(url: str, body: dict | None = None, timeout: float = 10) -> dict:
    with _open(url, body, timeout) as response:
        try:
            data = json.loads(response.read())
        except (ValueError, OSError) as e:
            raise LLMError("error", f"bad reply from {url}: {e}") from e
    return data if isinstance(data, dict) else {}


def stream_lines(url: str, body: dict, timeout: float) -> Iterator[str]:
    """The reply line by line. Closing the generator hangs up."""
    with _open(url, body, timeout) as response:
        try:
            for raw in response:
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    yield line
        except (TimeoutError, socket.timeout) as e:
            raise LLMError("timeout", "the model stopped answering") from e
        except OSError as e:
            raise LLMError("unavailable", str(e)) from e
