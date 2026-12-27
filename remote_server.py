# -*- coding: utf-8 -*-
"""PC 리모컨 서버 (포트 5002)

폰 앱 'PC 리모컨'에서 같은 Wi-Fi로 접속해 PC를 조종합니다.
- 볼륨 크게/작게/음소거, 재생/일시정지, 다음곡/이전곡
- 프로그램 열기 (탐색기, 엣지, 크롬, 유튜브, 메모장, 계산기)
- 마우스 이동/클릭, 키보드 입력
- PC 잠금, 절전, 종료 (앱에서 확인창을 거친 뒤에만 요청이 옵니다)
- 업데이트 제공: /version, /update.apk
- 연결 코드: 처음 한 번 폰에 8자리 코드 12345678을 입력해야 조종할 수 있어요

주의: 집 Wi-Fi 안에서만 쓰세요. 공유기 포트포워딩으로
인터넷에 열면 안 됩니다.
"""
import ctypes
import json
import secrets
import os
import subprocess
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 5002
HERE = os.path.dirname(os.path.abspath(__file__))
PAIRING_FILE = os.path.join(HERE, "pairing.json")
FIXED_CODE = "12345678"  # 사용자가 정한 고정 연결 코드


def load_pairing():
    """연결 코드와 발급된 토큰을 읽습니다. 코드는 12345678로 고정합니다."""
    data = {}
    if os.path.isfile(PAIRING_FILE):
        try:
            with open(PAIRING_FILE, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    data.setdefault("tokens", [])
    if data.get("code") != FIXED_CODE:
        data["code"] = FIXED_CODE
        save_pairing(data)
    return data


def save_pairing(data):
    with open(PAIRING_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def pairing_code():
    return load_pairing()["code"]


def regenerate_code():
    """연결 코드를 12345678로 되돌리고 기존 토큰을 모두 무효로 합니다."""
    data = {"code": FIXED_CODE, "tokens": []}
    save_pairing(data)
    return data["code"]


# PC 창 프로그램(app.py)이 연결 승인 팝업을 띄울 때 쓰는 콜백.
# 콜백이 없으면(서버만 따로 실행) 코드가 맞으면 바로 연결됩니다.
on_pair_request = None

# PC 창에서 12345678을 눌러 미리 허용해 둔 상태인지
_pre_approved = False


def allow_next_connection():
    """PC 창에서 '연결하시겠습니까?'에 예를 눌렀을 때 호출.
    다음 폰 연결 요청 한 번은 팝업 없이 바로 허용됩니다."""
    global _pre_approved
    _pre_approved = True


def pair_result(code):
    """(토큰 또는 None, 실패 메시지) 반환.
    코드가 맞아도 PC에서 승인 팝업을 취소하면 토큰이 발급되지 않습니다."""
    global _pre_approved
    data = load_pairing()
    if not code or not secrets.compare_digest(str(code).strip(), data["code"]):
        return None, "연결 코드가 틀렸어요"
    if _pre_approved:
        _pre_approved = False
    elif on_pair_request is not None:
        try:
            approved = on_pair_request()
        except Exception:
            approved = False
        if not approved:
            return None, "PC에서 연결을 취소했어요"
    token = secrets.token_hex(24)
    data["tokens"].append(token)
    save_pairing(data)
    return token, "연결됐어요"


def pair_with_code(code):
    token, _msg = pair_result(code)
    return token


def valid_token(token):
    if not token:
        return False
    return any(secrets.compare_digest(str(token), t)
               for t in load_pairing()["tokens"])
IS_WINDOWS = sys.platform.startswith("win")

# 가상 키 코드
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT = 0xB0
VK_MEDIA_PREV = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_RETURN = 0x0D
VK_BACK = 0x08
VK_SPACE = 0x20
VK_ESCAPE = 0x1B
VK_TAB = 0x09
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28

KEYS = {
    "enter": VK_RETURN,
    "backspace": VK_BACK,
    "space": VK_SPACE,
    "esc": VK_ESCAPE,
    "tab": VK_TAB,
    "left": VK_LEFT,
    "up": VK_UP,
    "right": VK_RIGHT,
    "down": VK_DOWN,
}

PROGRAMS = {
    "explorer": ["explorer.exe"],
    "edge": ["cmd", "/c", "start", "", "msedge"],
    "chrome": ["cmd", "/c", "start", "", "chrome"],
    "youtube": ["cmd", "/c", "start", "", "https://www.youtube.com"],
    "notepad": ["notepad.exe"],
    "calc": ["calc.exe"],
}


def press_key(vk):
    """Windows 가상 키를 눌렀다 뗍니다."""
    if not IS_WINDOWS:
        return False
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.03)
    user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
    return True


def type_text(text):
    """텍스트를 키보드 입력으로 보냅니다 (한글 포함, 유니코드 방식)."""
    if not IS_WINDOWS:
        return False
    user32 = ctypes.windll.user32

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                    ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                    ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ulong), ("ki", KEYBDINPUT),
                    ("padding", ctypes.c_ubyte * 8)]

    KEYEVENTF_UNICODE = 0x0004
    KEYEVENTF_KEYUP = 0x0002
    for ch in text:
        if ch == "\n":
            press_key(VK_RETURN)
            continue
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            inp = INPUT()
            inp.type = 1  # INPUT_KEYBOARD
            inp.ki.wVk = 0
            inp.ki.wScan = ord(ch)
            inp.ki.dwFlags = flags
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.01)
    return True


def mouse_move(dx, dy):
    if not IS_WINDOWS:
        return False
    user32 = ctypes.windll.user32

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    user32.SetCursorPos(pt.x + int(dx), pt.y + int(dy))
    return True


def mouse_click(button="left"):
    if not IS_WINDOWS:
        return False
    user32 = ctypes.windll.user32
    if button == "right":
        down, up = 0x0008, 0x0010  # RIGHTDOWN / RIGHTUP
    else:
        down, up = 0x0002, 0x0004  # LEFTDOWN / LEFTUP
    user32.mouse_event(down, 0, 0, 0, 0)
    time.sleep(0.03)
    user32.mouse_event(up, 0, 0, 0, 0)
    return True


def mouse_scroll(amount):
    if not IS_WINDOWS:
        return False
    ctypes.windll.user32.mouse_event(0x0800, 0, 0, int(amount), 0)  # WHEEL
    return True


def do_action(action, params):
    """동작 실행. (성공여부, 메시지) 반환."""
    if action == "vol_up":
        for _ in range(2):
            press_key(VK_VOLUME_UP)
        return True, "볼륨 크게"
    if action == "vol_down":
        for _ in range(2):
            press_key(VK_VOLUME_DOWN)
        return True, "볼륨 작게"
    if action == "mute":
        press_key(VK_VOLUME_MUTE)
        return True, "음소거 전환"
    if action == "play_pause":
        press_key(VK_MEDIA_PLAY_PAUSE)
        return True, "재생/일시정지"
    if action == "next":
        press_key(VK_MEDIA_NEXT)
        return True, "다음곡"
    if action == "prev":
        press_key(VK_MEDIA_PREV)
        return True, "이전곡"
    if action == "open":
        name = params.get("program", "")
        cmd = PROGRAMS.get(name)
        if not cmd:
            return False, "모르는 프로그램"
        if IS_WINDOWS:
            subprocess.Popen(cmd, shell=False)
        return True, name + " 열기"
    if action == "key":
        vk = KEYS.get(params.get("key", ""))
        if vk is None:
            return False, "모르는 키"
        press_key(vk)
        return True, "키 입력"
    if action == "type":
        text = params.get("text", "")[:500]
        type_text(text)
        return True, "글자 입력"
    if action == "mouse_move":
        mouse_move(params.get("dx", 0), params.get("dy", 0))
        return True, "마우스 이동"
    if action == "mouse_click":
        mouse_click(params.get("button", "left"))
        return True, "클릭"
    if action == "mouse_scroll":
        mouse_scroll(params.get("amount", 0))
        return True, "스크롤"
    if action == "lock":
        if IS_WINDOWS:
            ctypes.windll.user32.LockWorkStation()
        return True, "PC 잠금"
    if action == "sleep":
        if IS_WINDOWS:
            # 절전 (최대 절전 아님)
            ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
        return True, "절전"
    if action == "shutdown":
        if IS_WINDOWS:
            subprocess.Popen(["shutdown", "/s", "/t", "10"])
        return True, "10초 뒤 종료 (취소: shutdown /a)"
    if action == "restart":
        if IS_WINDOWS:
            subprocess.Popen(["shutdown", "/r", "/t", "10"])
        return True, "10초 뒤 다시 시작"
    return False, "모르는 동작"


def version_info():
    info = {"versionCode": 5, "versionName": "5.0", "app": "pc-remote"}
    path = os.path.join(HERE, "update.json")
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                info.update(json.load(f))
        except Exception:
            pass
    apk = find_apk()
    if apk:
        info["apk"] = os.path.basename(apk)
        info["size"] = os.path.getsize(apk)
    return info


def find_apk():
    best = None
    for name in os.listdir(HERE):
        if name.lower().endswith(".apk"):
            path = os.path.join(HERE, name)
            if best is None or os.path.getmtime(path) > os.path.getmtime(best):
                best = path
    return best


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            self.send_json({"ok": True, "app": "pc-remote"})
        elif parsed.path == "/version":
            self.send_json(version_info())
        elif parsed.path == "/update.apk":
            apk = find_apk()
            if not apk:
                self.send_json({"ok": False, "error": "apk 없음"}, 404)
                return
            with open(apk, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type",
                             "application/vnd.android.package-archive")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif parsed.path == "/":
            self.send_json({"ok": True, "app": "pc-remote",
                            "설명": "폰 앱 PC 리모컨용 서버예요."})
        else:
            self.send_json({"ok": False, "error": "없는 주소"}, 404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path not in ("/action", "/pair"):
            self.send_json({"ok": False, "error": "없는 주소"}, 404)
            return
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            params = json.loads(raw.decode("utf-8"))
        except Exception:
            params = {}
        if parsed.path == "/pair":
            # 코드가 맞으면 PC 창에 "이 컴퓨터에 연결하려고 합니다"
            # 대화상자가 뜨고, 확인을 눌러야 토큰이 발급됩니다.
            token, msg = pair_result(params.get("code", ""))
            if token:
                self.send_json({"ok": True, "token": token,
                                "message": msg})
            else:
                code_http = 403 if "취소" in msg else 401
                self.send_json({"ok": False, "message": msg}, code_http)
            return
        token = self.headers.get("X-Token") or params.pop("token", "")
        if not valid_token(token):
            self.send_json({"ok": False, "need_pairing": True,
                            "message": "연결 코드가 필요해요"}, 401)
            return
        action = params.pop("action", "")
        try:
            ok, msg = do_action(action, params)
        except Exception as e:
            ok, msg = False, str(e)
        self.send_json({"ok": ok, "message": msg}, 200 if ok else 400)


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("PC 리모컨 서버 시작: 포트 %d" % PORT)
    print("폰 앱에서 같은 Wi-Fi로 자동 연결돼요. 이 창을 닫으면 꺼져요.")
    print("연결 코드:", pairing_code())
    apk = find_apk()
    if apk:
        print("업데이트 제공 중:", os.path.basename(apk))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("종료")


if __name__ == "__main__":
    main()
