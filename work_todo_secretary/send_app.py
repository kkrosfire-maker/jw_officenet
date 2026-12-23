"""Claude 데스크톱 앱 입력칸에 올라온 질문을 '메시지 보내기' 버튼으로 보낸다. 비서가 따로 띄워 실행한다.
키보드를 흉내 내지 않는다. 입력칸 내용이 질문과 똑같을 때만 눌러서, 쓰다 만 글이 같이 나가지 않는다."""
import sys
import time

SEND_NAMES = ("메시지 보내기", "Send message")


def same(draft, question):
    return "".join(draft.split()) == "".join(question.split())


def send(question, wait=20):
    from pywinauto import Desktop
    window = Desktop(backend="uia").window(title="Claude", class_name="Chrome_WidgetWin_1")
    end = time.monotonic() + wait
    while time.monotonic() < end:
        try:
            items = window.wrapper_object().descendants()
            if any(e.element_info.control_type == "Edit" and same(e.iface_value.CurrentValue, question)
                   for e in items if e.element_info.class_name.startswith("tiptap")):
                for e in items:
                    if e.element_info.control_type == "Button" and e.element_info.name in SEND_NAMES:
                        e.iface_invoke.Invoke()
                        return True
        except Exception:  # 앱이 뜨는 중이거나 화면이 바뀌는 중
            pass
        time.sleep(.5)
    return False


if __name__ == "__main__":
    sys.exit(0 if send(sys.argv[1]) else 1)
