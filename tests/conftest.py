"""共享测试夹具：按文件路径加载带连字符的脚本模块。"""
import importlib.util
import os

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_PATH = os.path.join(REPO_ROOT, "rlogin-cmd.py")


@pytest.fixture(scope="session")
def mod():
    """加载 rlogin-cmd.py 为可测试模块。"""
    spec = importlib.util.spec_from_file_location("rlogin_cmd", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
