"""카톡 화면을 쓰는 작업이 겹치지 않게 하는 잠금. 프로세스가 끝나면 저절로 풀린다."""
from __future__ import annotations

import contextlib
import fcntl
import os
import time

HELD = 'KAKAO_UI_LOCKED'  # 잠근 쪽이 부른 자식은 다시 잠그지 않는다


class UiBusy(RuntimeError):
    pass


@contextlib.contextmanager
def ui_lock(wait: float = 90):
    if os.environ.get(HELD):
        yield
        return
    path = os.environ.get('KAKAO_UI_LOCK') or os.path.expanduser('~/Library/Caches/kakaocli-skill/ui.lock')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f:
        end = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise UiBusy('UI_BUSY 다른 작업이 카톡 화면을 쓰고 있다') from None
                time.sleep(0.2)
        os.environ[HELD] = '1'
        try:
            yield
        finally:
            os.environ.pop(HELD, None)
