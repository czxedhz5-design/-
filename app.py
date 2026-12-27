# -*- coding: utf-8 -*-
"""PC 리모컨 - PC 창 프로그램

폰 앱으로 할 수 있는 걸 PC에서도 할 수 있어요.
- 리모컨 서버 켜기/끄기 (폰 연결용, 포트 5002)
- 볼륨/재생 버튼, 프로그램 열기, 잠금/절전/종료
- 폰이 마지막으로 접속한 시간 표시
- 컴퓨터 켜질 때 자동 실행 켜기/끄기 (시작프로그램 등록)
- 폰에서 연결 코드 12345678을 입력하면 "이 컴퓨터에 연결하려고
  합니다" 대화상자가 뜨고, 확인을 눌러야 연결됩니다
"""
import os
import socket
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox
from http.server import ThreadingHTTPServer

import remote_server as rs

server = None
server_thread = None
last_phone = {"time": None, "action": ""}

# 폰 연결 요청을 서버 스레드에서 창 스레드로 넘기는 큐
pair_queue = queue.Queue()

_orig_do_action = rs.do_action


def tracked_do_action(action, params):
    last_phone["time"] = time.time()
    last_phone["action"] = action
    return _orig_do_action(action, params)


rs.do_action = tracked_do_action


def request_pair_approval():
    """폰이 코드를 맞게 입력했을 때 서버 스레드에서 호출됩니다.
    창에 승인 대화상자를 띄우고 확인/취소 결과를 기다립니다."""
    result = {"approved": False}
    done = threading.Event()
    pair_queue.put((result, done))
    # 60초 안에 답이 없으면 거부로 처리
    done.wait(60)
    return result["approved"]


rs.on_pair_request = request_pair_approval


def local_ips():
    """이 PC의 IP 주소 목록 (폰에 입력할 주소)."""
    ips = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None,
                                       socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    if not ips:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect(("8.8.8.8", 80))
            ips.append(sock.getsockname()[0])
            sock.close()
        except Exception:
            pass
    return ips or ["IP를 못 찾았어요"]


# ---------- 컴퓨터 켜질 때 자동 실행 ----------
AUTOSTART_NAME = "PC리모컨자동실행.bat"


def startup_folder():
    appdata = os.environ.get("APPDATA", "")
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu",
                        "Programs", "Startup")


def autostart_path():
    return os.path.join(startup_folder(), AUTOSTART_NAME)


def autostart_enabled():
    return os.path.isfile(autostart_path())


def set_autostart(enabled):
    """시작프로그램 폴더에 자동 실행 파일을 만들거나 지웁니다."""
    path = autostart_path()
    if not enabled:
        if os.path.isfile(path):
            os.remove(path)
        return True
    folder = startup_folder()
    if not os.path.isdir(folder):
        return False
    here = os.path.dirname(os.path.abspath(__file__))
    python = sys.executable
    # 창 없이 뜨는 pythonw가 있으면 그걸 씁니다
    pythonw = os.path.join(os.path.dirname(python), "pythonw.exe")
    if os.path.isfile(pythonw):
        python = pythonw
    lines = [
        "@echo off",
        'cd /d "%s"' % here,
        'start "" "%s" app.py --autostart' % python,
        "",
    ]
    # 한글 경로가 깨지지 않게 cp949로 저장
    with open(path, "w", encoding="cp949", errors="replace") as f:
        f.write("\r\n".join(lines))
    return True


def start_server(status_label, toggle_btn):
    global server, server_thread
    if server is not None:
        server.shutdown()
        server = None
        status_label.config(text="서버 꺼짐 (폰 연결 안 됨)")
        toggle_btn.config(text="서버 켜기")
        return
    try:
        server = ThreadingHTTPServer(("0.0.0.0", rs.PORT), rs.Handler)
    except OSError as e:
        messagebox.showerror("서버 켜기 실패",
                             "포트를 열 수 없어요. 이미 켜져 있는지 확인해줘.\n" + str(e))
        server = None
        return
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    status_label.config(text="서버 켜짐 (포트 %d) - 폰 앱 설정에서 IP로 연결해줘" % rs.PORT)
    toggle_btn.config(text="서버 끄기")


def act(action, params=None, confirm=None):
    if confirm and not messagebox.askyesno("확인", confirm):
        return
    ok, msg = _orig_do_action(action, params or {})
    if not ok:
        messagebox.showwarning("실패", msg)


def main():
    root = tk.Tk()
    root.title("PC 리모컨")
    root.geometry("560x980")

    tk.Label(root, text="PC 리모컨", font=("맑은 고딕", 22, "bold")).pack(pady=12)

    status = tk.Label(root, text="서버 꺼짐 (폰 연결 안 됨)",
                      font=("맑은 고딕", 12))
    status.pack()
    phone_label = tk.Label(root, text="폰 접속 기록 없음",
                           font=("맑은 고딕", 11), fg="gray")
    phone_label.pack(pady=4)
    allow_label = tk.Label(root, text="", font=("맑은 고딕", 11),
                           fg="#1565c0")
    allow_label.pack()

    tk.Label(root, text="폰에 입력할 IP 주소 : 포트",
             font=("맑은 고딕", 13, "bold")).pack(pady=(10, 0))
    ip_label = tk.Label(root, text="", font=("맑은 고딕", 30, "bold"),
                        fg="#1565c0")
    ip_label.pack()
    tk.Label(root, text="폰 앱 ⚙ 설정 > 🌐 IP 주소로 연결에 그대로 입력해줘",
             font=("맑은 고딕", 11), fg="gray").pack()

    def refresh_ip():
        ip_label.config(text="  /  ".join(
            "%s : %d" % (ip, rs.PORT) for ip in local_ips()))
        root.after(5000, refresh_ip)

    refresh_ip()

    toggle = tk.Button(root, text="서버 켜기", font=("맑은 고딕", 14),
                       height=2)
    toggle.config(command=lambda: start_server(status, toggle))
    toggle.pack(fill="x", padx=20, pady=8)

    # 컴퓨터 켜질 때 자동 실행
    auto_var = tk.BooleanVar(value=autostart_enabled())

    def toggle_autostart():
        want = auto_var.get()
        try:
            ok = set_autostart(want)
        except Exception as e:
            ok = False
            messagebox.showerror("자동 실행 설정 실패", str(e))
        if not ok:
            auto_var.set(autostart_enabled())
            return
        if want:
            messagebox.showinfo(
                "자동 실행 켜짐",
                "이제 컴퓨터를 켜면 PC 리모컨 서버가 자동으로 열려요.")
        else:
            messagebox.showinfo("자동 실행 꺼짐",
                                "컴퓨터를 켜도 자동으로 열리지 않아요.")

    tk.Checkbutton(root, text="컴퓨터 켜질 때 자동 실행",
                   font=("맑은 고딕", 13), variable=auto_var,
                   command=toggle_autostart).pack(pady=4)

    tk.Label(root, text="폰 연결 코드", font=("맑은 고딕", 13, "bold")).pack(pady=(10, 0))
    code_label = tk.Label(root, text=rs.pairing_code(),
                          font=("맑은 고딕", 40, "bold"), fg="#1565c0",
                          cursor="hand2")
    code_label.pack()
    tk.Label(root, text="폰 앱에서 12345678을 입력하면 이 컴퓨터에\n"
                        "\"연결하려고 합니다\" 대화상자가 떠요",
             font=("맑은 고딕", 11), fg="gray").pack()

    def ask_connect():
        """12345678을 누르면 뜨는 연결 확인 팝업."""
        if messagebox.askyesno("연결", "연결하시겠습니까?"):
            rs.allow_next_connection()
            allow_label.config(
                text="연결 허용됨 - 폰에서 12345678을 입력하면 바로 연결돼요")
        else:
            allow_label.config(text="")

    # 코드 숫자를 눌러도 팝업이 떠요
    code_label.bind("<Button-1>", lambda e: ask_connect())

    entry_frame = tk.Frame(root)
    entry_frame.pack(pady=6)
    code_entry = tk.Entry(entry_frame, font=("맑은 고딕", 16), width=12,
                          justify="center")
    code_entry.pack(side="left", padx=4)

    def entry_connect():
        if code_entry.get().strip() == rs.pairing_code():
            ask_connect()
        else:
            messagebox.showwarning("연결 코드", "코드가 틀렸어요. 12345678을 입력해줘")

    tk.Button(entry_frame, text="연결", font=("맑은 고딕", 13),
              command=entry_connect).pack(side="left", padx=4)
    code_entry.bind("<Return>", lambda e: entry_connect())

    def new_code():
        if messagebox.askyesno("코드 되돌리기",
                               "코드를 12345678로 되돌리면 연결됐던 폰은 다시 입력해야 해요. 할까요?"):
            code_label.config(text=rs.regenerate_code())

    tk.Button(root, text="🔁 코드 12345678로 되돌리기", font=("맑은 고딕", 12),
              command=new_code).pack(padx=20, pady=6)

    def poll_pair_requests():
        """폰 연결 요청이 오면 승인 대화상자를 띄웁니다."""
        try:
            while True:
                result, done = pair_queue.get_nowait()
                root.deiconify()
                root.lift()
                root.attributes("-topmost", True)
                approved = messagebox.askyesno(
                    "폰 연결 요청",
                    "이 컴퓨터에 연결하려고 합니다.\n"
                    "폰 연결을 허용할까요?",
                    parent=root)
                root.attributes("-topmost", False)
                result["approved"] = bool(approved)
                if approved:
                    last_phone["time"] = time.time()
                    last_phone["action"] = "연결 승인"
                    allow_label.config(text="폰이 연결됐어요")
                done.set()
        except queue.Empty:
            pass
        root.after(300, poll_pair_requests)

    poll_pair_requests()

    def refresh_phone():
        if last_phone["time"]:
            ago = int(time.time() - last_phone["time"])
            phone_label.config(
                text="폰 연결됨 - 마지막 동작: %s (%d초 전)"
                     % (last_phone["action"], ago))
        root.after(1000, refresh_phone)

    refresh_phone()

    def section(text):
        tk.Label(root, text=text, font=("맑은 고딕", 13, "bold"),
                 anchor="w").pack(fill="x", padx=20, pady=(14, 2))

    def row(buttons):
        frame = tk.Frame(root)
        frame.pack(fill="x", padx=20)
        for text, cmd in buttons:
            tk.Button(frame, text=text, font=("맑은 고딕", 12), height=2,
                      command=cmd).pack(side="left", expand=True,
                                         fill="x", padx=3, pady=3)

    section("볼륨 / 재생")
    row([("🔉 작게", lambda: act("vol_down")),
         ("🔇 음소거", lambda: act("mute")),
         ("🔊 크게", lambda: act("vol_up"))])
    row([("⏮ 이전곡", lambda: act("prev")),
         ("⏯ 재생/정지", lambda: act("play_pause")),
         ("⏭ 다음곡", lambda: act("next"))])

    section("프로그램 열기")
    row([("📁 탐색기", lambda: act("open", {"program": "explorer"})),
         ("🌐 엣지", lambda: act("open", {"program": "edge"})),
         ("▶ 유튜브", lambda: act("open", {"program": "youtube"}))])
    row([("🟢 크롬", lambda: act("open", {"program": "chrome"})),
         ("📝 메모장", lambda: act("open", {"program": "notepad"})),
         ("🧮 계산기", lambda: act("open", {"program": "calc"}))])

    section("PC 전원")
    row([("🔒 잠금", lambda: act("lock", confirm="PC를 잠글까요?")),
         ("😴 절전", lambda: act("sleep", confirm="PC를 절전으로 보낼까요?")),
         ("⏻ 종료", lambda: act("shutdown", confirm="PC를 종료할까요?"))])

    tk.Label(root,
             text="집 안 IP로 쓰는 게 안전해요. 집 밖에서 쓰려면 공유기\n"
                  "포트포워딩이 필요한데, 인터넷에 열리면 위험해요.",
             font=("맑은 고딕", 10), fg="gray").pack(pady=16)

    # 창 열면 서버 자동 켜기
    start_server(status, toggle)

    # 컴퓨터 켜질 때 자동 실행으로 열린 경우 창은 최소화해 둡니다
    if "--autostart" in sys.argv:
        root.iconify()

    root.mainloop()


if __name__ == "__main__":
    main()
