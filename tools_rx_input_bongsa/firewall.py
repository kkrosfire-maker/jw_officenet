"""다른 기기의 접속을 막는 Windows 방화벽에 이 프로그램의 허용 규칙을 넣는다."""
import ctypes
import os
import sys
import winreg

RULE = "Bongsa 5070"
KEY = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules"


def _inbound_rules():
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, KEY) as key:
        for i in range(winreg.QueryInfoKey(key)[1]):
            fields = dict(f.split("=", 1) for f in str(winreg.EnumValue(key, i)[1]).split("|") if "=" in f)
            if fields.get("Dir") == "In" and fields.get("Active") == "TRUE":
                yield fields


def allowed():
    """허용 규칙이 모든 네트워크 종류에 있고, 이 실행파일을 막는 규칙이 없으면 True."""
    exe = sys.executable.lower()
    ok = False
    for rule in _inbound_rules():
        if rule.get("Action") == "Block" and os.path.expandvars(rule.get("App", "")).lower() == exe:
            return False
        if rule.get("Action") == "Allow" and rule.get("Name") == RULE and "Profile" not in rule:
            ok = True
    return ok


def allow(port):
    """관리자 확인 창을 띄워 규칙을 넣는다. 사용자가 '아니요'를 누르면 False."""
    netsh = "netsh advfirewall firewall"
    commands = [f'{netsh} delete rule name="{RULE}"']
    if getattr(sys, "frozen", False):  # 예전에 '취소'를 눌러 생긴 차단 규칙 제거. 소스 실행 때는 python 규칙을 지우지 않는다
        commands.append(f'{netsh} delete rule name=all dir=in program="{sys.executable}"')
    commands.append(f'{netsh} add rule name="{RULE}" dir=in action=allow protocol=TCP localport={port}'
                    ' profile=any remoteip=localsubnet')
    return ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", "/c " + " & ".join(commands), None, 0) > 32
