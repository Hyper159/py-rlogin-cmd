"""rlogin-cmd.py 的纯逻辑单元测试（不需要真实服务器）。"""
import socket
import struct

import pytest


class FakeSocket:
    """模拟 TCP socket，记录发送内容并按队列返回接收内容。"""

    def __init__(self, recv_responses=None):
        self.recv_responses = list(recv_responses or [])
        self.sent = bytearray()
        self.timeouts = []

    def sendall(self, data):
        self.sent.extend(data)

    def recv(self, _n):
        if not self.recv_responses:
            return b""
        return self.recv_responses.pop(0)

    def settimeout(self, value):
        self.timeouts.append(value)


# ── 字节解码 ──────────────────────────────────────────────────────────

def test_decode_utf8(mod):
    assert mod._decode_remote("中文".encode("utf-8")) == "中文"


def test_decode_ascii(mod):
    assert mod._decode_remote(b"hello world") == "hello world"


def test_decode_gbk_fallback(mod):
    assert mod._decode_remote("中文".encode("gbk")) == "中文"


def test_decode_latin1_fallback(mod):
    assert mod._decode_remote(b"\xff") == "\xff"


def test_decode_empty(mod):
    assert mod._decode_remote(b"") == ""


# ── ANSI / 控制字符清理 ───────────────────────────────────────────────

def test_strip_ansi_color(mod):
    assert mod._strip_ansi("\x1b[31mred\x1b[0m") == "red"


def test_strip_ansi_osc_title(mod):
    assert mod._strip_ansi("\x1b]0;title\x07text") == "text"


def test_strip_crlf(mod):
    assert mod._strip_ansi("a\r\nb\rc") == "a\nb\nc"


def test_strip_null_bytes(mod):
    assert mod._strip_ansi("a\x00b\x00") == "ab"


# ── 提示符检测 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "test-host:/opt/app$",
    "user@host:~$ ",
    "root@server #",
    "C:\\> ",
])
def test_is_prompt_yes(mod, text):
    assert mod._is_shell_prompt(text) is True


@pytest.mark.parametrize("text", [
    "some command output\n",
    "total 100",
    "",
    "   ",
])
def test_is_prompt_no(mod, text):
    assert mod._is_shell_prompt(text) is False


# ── rlogin 握手 ──────────────────────────────────────────────────────

def test_handshake_success_bytes(mod):
    sock = FakeSocket([b"\x00"])
    ret, err = mod.rlogin_handshake(sock, "local", "remote")

    assert ret == 0
    assert err == ""
    assert sock.sent == (
        b"\x00" b"local\x00" b"remote\x00" b"TERM=xterm-color/115200\x00"
    )


def test_handshake_denial(mod):
    sock = FakeSocket([b"X", b"Permission denied\n", b""])
    ret, err = mod.rlogin_handshake(sock, "local", "remote")

    assert ret == -1
    assert "Permission denied" in err


def test_handshake_eof(mod):
    sock = FakeSocket([b""])
    ret, _err = mod.rlogin_handshake(sock, "local", "remote")
    assert ret == -1


# ── 窗口大小报文 ──────────────────────────────────────────────────────

def test_send_winsize_format(mod):
    sock = FakeSocket()
    mod._send_winsize(sock, 24, 80)

    assert sock.sent[:4] == b"\xff\xffss"
    assert sock.sent[4:] == struct.pack("!HHHH", 24, 80, 0, 0)


# ── 保留端口绑定（在本机实际绑定一次）────────────────────────────────

def test_bind_reserved_port_or_fallback(mod):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        ok = mod._bind_reserved_port(sock)
        assert ok is True
        port = sock.getsockname()[1]
        if 512 <= port <= 1023:
            return
        # 无特权环境（例如 Linux CI）会回退到系统分配的临时端口
        assert port >= 1024
    finally:
        sock.close()
