#!/usr/bin/env python3
"""
rlogin.py - 简化版 rlogin 客户端 (Python 实现)
================================================
直接复用当前 PowerShell/CMD 控制台，不弹出新窗口。
使用标准库 socket + msvcrt (Windows) 实现。

用法:
    python rlogin.py hostname
    python rlogin.py -l admin 192.0.2.10
    python rlogin.py -l user -p 513 server.local

核心特性:
    * 标准 BSD rlogin 协议 (RFC 1282)
    * 保留端口绑定 (512-1023) — 通过服务端验证
    * 原始键盘模式 — 按键直接透传
    * 方向键/Home/End 等功能键 → VT/ANSI 转义序列
    * 方向键支持 ↑↓←→ / Home / End / PgUp / PgDn / F1-F12
    * 窗口大小变化自动同步到服务端
    * ``~.`` (tilde + dot) 退出会话

退出方式 (任选其一):
    ~.          优雅断开 (发到远程再回来)
    Ctrl+反斜杠  本地硬退 (立即终止，不发送到远程)
    Ctrl+C      发送到远程 shell (中断远程命令，不退出 rlogin)

依赖:
    * Python 3.6+  (标准库)
    * msvcrt 模块   (仅 Windows)

注意:
    为正确显示中文，建议设置环境变量:
        Windows PowerShell: $env:PYTHONIOENCODING='utf-8'
        CMD: set PYTHONIOENCODING=utf-8
"""

import argparse
import errno
import socket
import sys
import threading
import time

# ---------------------------------------------------------------------------
# Windows 控制台原始输入 (raw mode) 支持
# ---------------------------------------------------------------------------
_IS_WINDOWS = (sys.platform == 'win32')

if _IS_WINDOWS:
    import msvcrt
    import ctypes
    from ctypes import wintypes

    # Windows API 常量
    STD_INPUT_HANDLE  = -10
    STD_OUTPUT_HANDLE = -11
    ENABLE_LINE_INPUT     = 0x0002
    ENABLE_ECHO_INPUT     = 0x0004
    ENABLE_PROCESSED_INPUT = 0x0100
    ENABLE_WINDOW_INPUT   = 0x0008
    ENABLE_MOUSE_INPUT    = 0x0010
    ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004

    kernel32 = ctypes.windll.kernel32


class _ConsoleRaw:
    """Windows 控制台原始模式上下文管理器"""

    def __init__(self):
        self._stdin_handle = None
        self._old_mode     = None
        self._saved        = False

    def __enter__(self):
        if not _IS_WINDOWS:
            return self

        handle = kernel32.GetStdHandle(STD_INPUT_HANDLE)
        if handle == wintypes.HANDLE(-1).value:
            return self

        mode = wintypes.DWORD()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            self._stdin_handle = handle
            self._old_mode     = mode.value
            # 关闭行缓冲/回显/处理，开启窗口和鼠标事件
            new_mode = (self._old_mode
                        | ENABLE_WINDOW_INPUT
                        | ENABLE_MOUSE_INPUT)
            new_mode &= ~(ENABLE_LINE_INPUT
                          | ENABLE_ECHO_INPUT
                          | ENABLE_PROCESSED_INPUT)
            if kernel32.SetConsoleMode(handle, wintypes.DWORD(new_mode)):
                self._saved = True

        return self

    def __exit__(self, *exc):
        if self._saved and self._old_mode is not None:
            kernel32.SetConsoleMode(self._stdin_handle,
                                    wintypes.DWORD(self._old_mode))
            self._saved = False
        return False


# ---------------------------------------------------------------------------
# 方向键等 → VT/ANSI 转义序列
# ---------------------------------------------------------------------------

# Windows: VK_* 虚拟键码 → VT 序列
_VK_TO_VT = {
    0x24: "\x1b[H",   # HOME
    0x23: "\x1b[F",   # END
    0x21: "\x1b[5~",  # PAGE UP
    0x22: "\x1b[6~",  # PAGE DOWN
    0x2D: "\x1b[2~",  # INSERT
    0x2E: "\x1b[3~",  # DELETE
    0x25: "\x1b[D",   # LEFT
    0x27: "\x1b[C",   # RIGHT
    0x26: "\x1b[A",   # UP
    0x28: "\x1b[B",   # DOWN
    # F1-F12
    0x70: "\x1b[[A", 0x71: "\x1b[[B", 0x72: "\x1b[[C", 0x73: "\x1b[[D",
    0x74: "\x1b[[E", 0x75: "\x1b[17~", 0x76: "\x1b[18~", 0x77: "\x1b[19~",
    0x78: "\x1b[20~", 0x79: "\x1b[21~", 0x7A: "\x1b[23~", 0x7B: "\x1b[24~",
}


# ---------------------------------------------------------------------------
# 保留端口绑定 (512-1023)
# ---------------------------------------------------------------------------

def _bind_reserved_port(sock):
    """
    尝试绑定一个 512-1023 之间的端口 (rlogin 协议要求)。
    Windows 虽然不强制特权端口，但服务端会检查客户端源端口。
    """
    # 从 1023 往下试
    for port in range(1023, 511, -1):
        try:
            sock.bind(('0.0.0.0', port))
            return True
        except OSError as e:
            if e.errno == errno.EADDRINUSE:
                continue
            # 其他错误 (如权限) 也继续尝试其他端口
            continue
    # 如果都失败，让系统分配一个
    try:
        sock.bind(('0.0.0.0', 0))
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# rlogin 握手协议
# ---------------------------------------------------------------------------

def rlogin_handshake(sock, local_user: str, remote_user: str):
    """
    发送 rlogin 握手:
        \0 + local_user\0 + remote_user\0 + "TERM=xterm-color/115200"\0
    返回: 0=成功, -1=失败
    """
    # null byte 起始标记
    sock.sendall(b'\x00')
    # 本地用户名
    sock.sendall(local_user.encode() + b'\x00')
    # 远程用户名
    sock.sendall(remote_user.encode() + b'\x00')
    # 终端类型/速度
    sock.sendall(b'TERM=xterm-color/115200\x00')

    # 读取服务端确认
    confirm = sock.recv(1)
    if not confirm:
        try:
            print("rlogin: 服务端未响应握手", file=sys.stderr)
        except UnicodeEncodeError:
            safe_msg = "rlogin: 服务端未响应握手".encode(sys.stderr.encoding or 'utf-8', errors='replace').decode(sys.stderr.encoding or 'utf-8', errors='replace')
            print(f"{safe_msg}", file=sys.stderr)
        return -1

    if confirm != b'\x00':
        if confirm == b'\x01':
            try:
                print("rlogin: 连接被服务端拒绝", file=sys.stderr)
            except UnicodeEncodeError:
                safe_msg = "rlogin: 连接被服务端拒绝".encode(sys.stderr.encoding or 'utf-8', errors='replace').decode(sys.stderr.encoding or 'utf-8', errors='replace')
                print(f"{safe_msg}", file=sys.stderr)
        else:
            # 读取完整错误消息
            msg = bytearray(confirm)
            while True:
                try:
                    sock.settimeout(1.0)
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    msg.extend(chunk)
                    if b'\n' in chunk or b'\r' in chunk:
                        break
                except socket.timeout:
                    break
            sock.settimeout(None)
            try:
                print("rlogin 服务端:", msg.decode(errors='replace'),
                      file=sys.stderr)
            except UnicodeEncodeError:
                safe_output = f"rlogin 服务端: {msg.decode(errors='replace')}".encode(sys.stderr.encoding or 'utf-8', errors='replace').decode(sys.stderr.encoding or 'utf-8', errors='replace')
                print(f"{safe_output}", file=sys.stderr)
            except Exception:
                pass
        return -1

    return 0


# ---------------------------------------------------------------------------
# 窗口大小消息
# ---------------------------------------------------------------------------

def _send_winsize(sock, rows, cols):
    """
    发送窗口大小变化给服务端:
        \xff\xff 's' 's' + winsize struct (8 bytes, network byte order)
    """
    import struct
    pkt = b'\xff\xffss' + struct.pack('!HHHH', rows, cols, 0, 0)
    try:
        sock.sendall(pkt)
    except OSError:
        pass


def _get_console_size():
    """获取当前控制台窗口大小 (行数, 列数)"""
    if not _IS_WINDOWS:
        try:
            import termios
            import fcntl
            import struct
            fd = sys.stdout.fileno()
            winsize = struct.pack('HHHH', 0, 0, 0, 0)
            winsize = fcntl.ioctl(fd, termios.TIOCGWINSZ, winsize)
            rows, cols = struct.unpack('HHHH', winsize)[:2]
            return rows, cols
        except Exception:
            return 24, 80

    # Windows
    try:
        h = kernel32.GetStdHandle(STD_OUTPUT_HANDLE)
        csbi = wintypes.CONSOLE_SCREEN_BUFFER_INFO()
        if kernel32.GetConsoleScreenBufferInfo(h, ctypes.byref(csbi)):
            rows = csbi.srWindow.Bottom - csbi.srWindow.Top + 1
            cols = csbi.srWindow.Right - csbi.srWindow.Left + 1
            return rows, cols
    except Exception:
        pass
    return 24, 80


# ── 远程字节解码 (UTF-8 为主，兼容 GBK 中文) ─────────────────────────

def _decode_remote(data: bytes) -> str:
    """
    解码远程服务器字节流，优先 UTF-8，失败则尝试 GBK，最后用 latin-1 保底。
    适用于中文 AIX 系统输出。
    """
    if not data:
        return ""
    
    # 先尝试完整 UTF-8 解码 (AIX 中文系统常用)
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        pass
    
    # UTF-8 失败，尝试 GBK (另一种常见编码)
    try:
        return data.decode('gbk')
    except UnicodeDecodeError:
        pass
    
    # 都失败则用 latin-1 保底 (不会抛异常)
    return data.decode('latin-1', errors='replace')


# ---------------------------------------------------------------------------
# Reader 线程: socket → stdout
# ---------------------------------------------------------------------------

class ReaderThread(threading.Thread):
    def __init__(self, sock, stop_event):
        super().__init__(daemon=True)
        self.sock = sock
        self.stop = stop_event

    def run(self):
        while not self.stop.is_set():
            try:
                data = self.sock.recv(65536)
                if not data:
                    # 安全打印关闭消息
                    try:
                        print("\n[rlogin] 连接被服务端关闭", file=sys.stderr)
                    except UnicodeEncodeError:
                        safe_msg = "[rlogin] 连接被服务端关闭".encode(sys.stderr.encoding or 'utf-8', errors='replace').decode(sys.stderr.encoding or 'utf-8', errors='replace')
                        print(f"\n{safe_msg}", file=sys.stderr)
                    self.stop.set()
                    break
                # 直接写 stdout (二进制模式避免编码问题)
                try:
                    sys.stdout.buffer.write(data)
                    sys.stdout.buffer.flush()
                except BrokenPipeError:
                    self.stop.set()
                    break
            except OSError as e:
                if self.stop.is_set():
                    break
                # 安全打印错误消息
                try:
                    print(f"\n[rlogin] 读取错误: {e}", file=sys.stderr)
                except UnicodeEncodeError:
                    safe_msg = f"[rlogin] 读取错误: {e}".encode(sys.stderr.encoding or 'utf-8', errors='replace').decode(sys.stderr.encoding or 'utf-8', errors='replace')
                    print(f"\n{safe_msg}", file=sys.stderr)
                self.stop.set()
                break


# ---------------------------------------------------------------------------
# Writer 循环: stdin → socket (Windows 版)
# ---------------------------------------------------------------------------

def _writer_loop_windows(sock, stop_event):
    """Windows 控制台原始输入处理"""
    esc_mode = False  # 处理 ~. 转义序列

    # 初始窗口大小
    prev_rows, prev_cols = _get_console_size()
    _send_winsize(sock, prev_rows, prev_cols)

    while not stop_event.is_set():
        # 检查窗口大小变化
        rows, cols = _get_console_size()
        if rows != prev_rows or cols != prev_cols:
            prev_rows, prev_cols = rows, cols
            _send_winsize(sock, rows, cols)

        # 使用 msvcrt.kbhit() + 读取
        if not msvcrt.kbhit():
            time.sleep(0.01)
            continue

        # 读取所有可用字符
        try:
            char = msvcrt.getwch()
        except Exception:
            break

        if char is None:
            continue

        # Ctrl+\ → 本地硬退 (立即终止，不发给远程)
        if char == '\x1c':  # Ctrl+\
            print("\n[rlogin] Ctrl+\\ — 本地终止连接",
                  file=sys.stderr)
            stop_event.set()
            break

        # Ctrl+C / Ctrl+D → 发送给远程 shell (不退出 rlogin)
        if char == '\x03':  # Ctrl+C
            try:
                sock.sendall(b'\x03')
            except OSError:
                stop_event.set()
            continue
        if char == '\x04':  # Ctrl+D (EOF)
            try:
                sock.sendall(b'\x04')
            except OSError:
                stop_event.set()
            continue

        # 普通字符: 处理 ~. 转义序列
        if esc_mode:
            esc_mode = False
            if char == '.':  # ~. 退出
                print("\n[rlogin] 退出 (按 Ctrl+C 恢复远程会话)",
                      file=sys.stderr)
                stop_event.set()
                break
            # 不是转义命令，把 ~ 和当前字符都发出去
            try:
                sock.sendall(b'~' + char.encode())
            except (OSError, UnicodeEncodeError):
                stop_event.set()
            continue

        if char == '~':
            esc_mode = True
            try:
                sock.sendall(b'~')
            except OSError:
                stop_event.set()
            continue

        # 虚拟键处理 (方向键等功能键会以 0x00 或 0xE0 前缀返回)
        if char == '\x00' or char == '\xe0':
            try:
                vk = msvcrt.getwch()
            except Exception:
                break
            if vk is None:
                continue
            vt_seq = _VK_TO_VT.get(ord(vk))
            if vt_seq:
                try:
                    sock.sendall(vt_seq.encode())
                except OSError:
                    stop_event.set()
            continue

        # 回车 → \r (rlogin 协议约定)
        if char == '\r' or char == '\n':
            try:
                sock.sendall(b'\r')
            except OSError:
                stop_event.set()
            continue

        # 普通字符 → 直接发送
        try:
            sock.sendall(char.encode())
        except (OSError, UnicodeEncodeError):
            stop_event.set()


# ---------------------------------------------------------------------------
# Writer 循环: stdin → socket (Unix 兼容 - 本项目在 Windows 用不到)
# ---------------------------------------------------------------------------

def _writer_loop_unix(sock, stop_event):
    """Unix 平台简化版 (使用 select 监听 stdin 和 socket)"""
    import select

    prev_rows, prev_cols = _get_console_size()
    _send_winsize(sock, prev_rows, prev_cols)

    esc_mode = False

    while not stop_event.is_set():
        rows, cols = _get_console_size()
        if rows != prev_rows or cols != prev_cols:
            prev_rows, prev_cols = rows, cols
            _send_winsize(sock, rows, cols)

        rlist, _, _ = select.select([sys.stdin], [], [], 0.1)
        if not rlist:
            continue

        try:
            char = sys.stdin.read(1)
        except (EOFError, KeyboardInterrupt):
            stop_event.set()
            break

        if not char:
            continue

        if char == '~':
            esc_mode = True
        elif esc_mode:
            esc_mode = False
            if char == '.':
                stop_event.set()
                break

        if char == '\n':
            char = '\r'
        try:
            sock.sendall(char.encode())
        except OSError:
            stop_event.set()
            break


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description='简化版 rlogin 客户端 — 直接复用当前控制台',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python rlogin.py 192.0.2.10
  python rlogin.py -l admin 192.0.2.10
  python rlogin.py -l user -p 513 server.local

在会话中:
  ~.        退出 rlogin
  Ctrl+C    发送给远程 shell
  Ctrl+D    发送 EOF 给远程 shell
"""
    )
    parser.add_argument('-l', dest='remote_user', default=None,
                        help='远程用户名 (默认同本地)')
    parser.add_argument('-i', dest='local_user', default=None,
                        help='本地用户名 (默认系统当前用户)')
    parser.add_argument('-p', dest='port', type=int, default=513,
                        help='服务端端口 (默认 513)')
    parser.add_argument('host', help='目标主机名或 IP')
    args = parser.parse_args()

    # 确定本地用户名
    local_user = args.local_user
    if not local_user:
        local_user = (socket.gethostname().split('.')[0] +
                      '_' + socket.getfqdn().split('.')[0])
        # 简化: 用主机名
        local_user = socket.gethostname().split('.')[0]

    remote_user = args.remote_user or local_user
    port = args.port

    print(f"连接 {args.host} (端口 {port}) 作为 {remote_user}@{args.host} ...")
    sys.stdout.flush()

    # ---------- 创建 socket ----------
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError as e:
        try:
            print(f"[错误] 创建 socket 失败: {e}", file=sys.stderr)
        except UnicodeEncodeError:
            safe_msg = f"[错误] 创建 socket 失败: {e}".encode(sys.stderr.encoding or 'utf-8', errors='replace').decode(sys.stderr.encoding or 'utf-8', errors='replace')
            print(f"{safe_msg}", file=sys.stderr)
        return 1

    # 绑定保留端口
    if not _bind_reserved_port(sock):
        try:
            print("[警告] 无法绑定保留端口 (可能影响某些服务端验证)",
                  file=sys.stderr)
        except UnicodeEncodeError:
            safe_msg = "[警告] 无法绑定保留端口 (可能影响某些服务端验证)".encode(sys.stderr.encoding or 'utf-8', errors='replace').decode(sys.stderr.encoding or 'utf-8', errors='replace')
            print(f"{safe_msg}", file=sys.stderr)

    # ---------- 连接 ----------
    try:
        sock.connect((args.host, port))
    except OSError as e:
        try:
            print(f"[错误] 连接 {args.host}:{port} 失败: {e}", file=sys.stderr)
        except UnicodeEncodeError:
            safe_msg = f"[错误] 连接 {args.host}:{port} 失败: {e}".encode(sys.stderr.encoding or 'utf-8', errors='replace').decode(sys.stderr.encoding or 'utf-8', errors='replace')
            print(f"{safe_msg}", file=sys.stderr)
        sock.close()
        return 1

    try:
        print("已连接。")
    except UnicodeEncodeError:
        safe_msg = "已连接。".encode(sys.stdout.encoding or 'utf-8', errors='replace').decode(sys.stdout.encoding or 'utf-8', errors='replace')
        print(f"{safe_msg}")
    sys.stdout.flush()

    # ---------- 握手 ----------
    if rlogin_handshake(sock, local_user, remote_user) != 0:
        sock.close()
        return 1

    # ---------- 启动 reader 线程 + writer 主循环 ----------
    stop_event = threading.Event()

    reader = ReaderThread(sock, stop_event)
    reader.start()

    try:
        # 进入原始模式
        with _ConsoleRaw():
            if _IS_WINDOWS:
                _writer_loop_windows(sock, stop_event)
            else:
                _writer_loop_unix(sock, stop_event)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()

    # ---------- 清理 ----------
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()

    reader.join(timeout=2.0)

    return 0


if __name__ == '__main__':
    sys.exit(main())
