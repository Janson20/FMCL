"""基岩版服务器列表 —— ``external_servers.txt`` 读写、校验与 RakNet 状态探测。

文件位于 ``<数据根>/minecraftpe/external_servers.txt``，每行 ``序号:名称:地址:端口``。
写入时有效行重排 1..N，无法解析的原始行原样附在末尾；原子替换写回。探测只用标准库
UDP socket 发送 RakNet Unconnected Ping（0x01）并解析 Unconnected Pong（0x1c）。
"""

from __future__ import annotations

import os
import secrets
import socket
import struct
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from logzero import logger

RAKNET_MAGIC = bytes.fromhex("00ffff00fefefefefdfdfdfd12345678")
DEFAULT_TIMEOUT = 2.0


class ServerFileError(Exception):
    """服务器列表文件读写失败；``code`` 是机器可读错误码。"""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = str(code)
        self.detail = str(detail or "")


def validate_server(name: Any, address: Any, port: Any) -> Dict[str, Any]:
    """校验一条服务器记录；失败返回 ``error`` 错误码，不抛异常。"""
    text_name = str(name or "").strip()
    if not text_name:
        return {"ok": False, "error": "server_name_required"}
    if len(text_name) > 64:
        return {"ok": False, "error": "server_name_too_long"}
    if any(ch in text_name for ch in (":", "\r", "\n")) or any(ord(ch) < 32 for ch in text_name):
        return {"ok": False, "error": "server_name_invalid"}
    text_address = str(address or "").strip()
    if not text_address:
        return {"ok": False, "error": "server_address_required"}
    if len(text_address) > 255 or ":" in text_address:
        return {"ok": False, "error": "server_address_invalid"}
    if any(ch.isspace() or ord(ch) < 32 for ch in text_address):
        return {"ok": False, "error": "server_address_invalid"}
    port_value: int
    if isinstance(port, bool):
        return {"ok": False, "error": "server_port_invalid"}
    try:
        port_value = int(str(port).strip())
    except (TypeError, ValueError):
        return {"ok": False, "error": "server_port_invalid"}
    if port_value < 1 or port_value > 65535:
        return {"ok": False, "error": "server_port_invalid"}
    return {"ok": True, "error": "", "name": text_name, "address": text_address, "port": port_value}


def read_servers(path: Any) -> Dict[str, Any]:
    """读取服务器文件，返回 ``{"rows": [...], "malformed": [原始行]}``。"""
    file_path = Path(str(path))
    result: Dict[str, Any] = {"rows": [], "malformed": []}
    if not file_path.is_file():
        return result
    try:
        text = file_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        logger.warning("读取服务器列表失败 %s: %s", file_path, exc)
        return result
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(":")
        if len(parts) != 4:
            result["malformed"].append(raw_line)
            continue
        try:
            index = int(parts[0])
            port = int(parts[3])
        except ValueError:
            result["malformed"].append(raw_line)
            continue
        name, address = parts[1].strip(), parts[2].strip()
        if index < 0 or not name or not address or port < 1 or port > 65535:
            result["malformed"].append(raw_line)
            continue
        result["rows"].append({"index": index, "name": name, "address": address, "port": port})
    return result


def write_servers(path: Any, rows: Sequence[Dict[str, Any]], malformed: Iterable[str] = ()) -> None:
    """校验并原子写回 ``external_servers.txt``；有效行重排 1..N，原始坏行附在末尾。"""
    file_path = Path(str(path))
    lines: List[str] = []
    index = 0
    for row in rows:
        checked = validate_server(row.get("name"), row.get("address"), row.get("port"))
        if not checked.get("ok"):
            raise ServerFileError(str(checked.get("error", "server_invalid")))
        index += 1
        lines.append(f"{index}:{checked['name']}:{checked['address']}:{checked['port']}")
    for line in malformed:
        text = str(line or "")
        if text.strip():
            lines.append(text)
    payload = "\r\n".join(lines) + ("\r\n" if lines else "")
    temp = file_path.with_name(f"{file_path.name}.tmp-{secrets.token_hex(4)}")
    try:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text(payload, encoding="utf-8")
        os.replace(temp, file_path)
    except OSError as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise ServerFileError("permission_denied", str(exc)) from exc


def _offline(error: str) -> Dict[str, Any]:
    return {
        "online": False,
        "error": error,
        "latencyMs": 0,
        "motd": "",
        "version": "",
        "protocol": 0,
        "players": 0,
        "maxPlayers": 0,
    }


def _parse_int(value: str) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def parse_pong(data: bytes, latency_ms: int = 0) -> Dict[str, Any]:
    """解析 Unconnected Pong；格式不对返回 offline/invalid_response。"""
    raw = bytes(data or b"")
    if len(raw) < 35 or raw[0] != 0x1C:
        return _offline("invalid_response")
    if raw[17:33] != RAKNET_MAGIC:
        return _offline("invalid_response")
    length = struct.unpack(">H", raw[33:35])[0]
    payload = raw[35 : 35 + length]
    if len(payload) < length:
        return _offline("invalid_response")
    text = payload.decode("utf-8", errors="replace")
    parts = text.split(";")
    return {
        "online": True,
        "error": "",
        "latencyMs": int(latency_ms),
        "edition": parts[0] if len(parts) > 0 else "",
        "motd": parts[1] if len(parts) > 1 else "",
        "protocol": _parse_int(parts[2]) if len(parts) > 2 else 0,
        "version": parts[3] if len(parts) > 3 else "",
        "players": _parse_int(parts[4]) if len(parts) > 4 else 0,
        "maxPlayers": _parse_int(parts[5]) if len(parts) > 5 else 0,
    }


def build_ping_packet() -> bytes:
    """构造 RakNet Unconnected Ping 数据包。"""
    timestamp = int(time.time() * 1000) & 0x7FFFFFFFFFFFFFFF
    guid = secrets.randbits(64)
    return struct.pack(">Bq", 0x01, timestamp) + RAKNET_MAGIC + struct.pack(">Q", guid)


def ping_server(address: str, port: Any, timeout: float = DEFAULT_TIMEOUT) -> Dict[str, Any]:
    """向服务器发送 RakNet Ping 并返回状态；任何异常都转成 ``online=False`` 的结果。"""
    host = str(address or "").strip()
    checked = validate_server("probe", host, port)
    if not checked.get("ok"):
        return _offline("invalid_address")
    port_value = int(checked["port"])
    try:
        infos = socket.getaddrinfo(host, port_value, type=socket.SOCK_DGRAM)
    except socket.gaierror:
        return _offline("resolve_failed")
    except OSError:
        return _offline("network_error")
    if not infos:
        return _offline("resolve_failed")
    infos = sorted(infos, key=lambda item: 0 if item[0] == socket.AF_INET else 1)
    family, socktype, proto, _canon, sockaddr = infos[0]
    packet = build_ping_packet()
    try:
        with socket.socket(family, socktype, proto) as sock:
            sock.settimeout(float(timeout))
            started = time.monotonic()
            sock.sendto(packet, sockaddr)
            data, _peer = sock.recvfrom(4096)
            latency_ms = int(round((time.monotonic() - started) * 1000))
    except (socket.timeout, TimeoutError):
        return _offline("timeout")
    except ConnectionRefusedError:
        return _offline("timeout")
    except OSError:
        return _offline("network_error")
    return parse_pong(data, latency_ms)


__all__ = [
    "DEFAULT_TIMEOUT",
    "RAKNET_MAGIC",
    "ServerFileError",
    "build_ping_packet",
    "parse_pong",
    "ping_server",
    "read_servers",
    "validate_server",
    "write_servers",
]
