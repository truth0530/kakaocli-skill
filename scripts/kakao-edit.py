#!/usr/bin/env python3
"""이미 보낸 내 글 하나를 카톡의 「수정」으로 고치고 DB로 확인한다(새 글을 보내지 않는다). 방 창이 열려 있어야 한다.

  python3 kakao-edit.py --chat-id <방> --post <logId> --expect-members <인원> --file <새 글>            # 미리보기(기본)
  python3 kakao-edit.py --chat-id <방> --post <logId> --expect-members <인원> --file <새 글> --apply    # 실제 수정

  (옵션 없음) DB와 창에서 그 글을 찾아 바뀔 줄을 보여 준다. 메뉴·입력칸은 안 건드린다. 말풍선을 찾느라 창이 스크롤될 수 있다.
  --probe     수정 상태까지 열었다가 취소한다(시험용).   --menu-only  메뉴만 열었다 닫는다(시험용).
  --base      새 글을 만들 때 본 지금 글. 그사이 글이 바뀌었으면 덮지 않고 멈춘다.
  --window    창 제목. DB에 방 이름이 비어 있을 때 준다.

끝 줄 EDIT_OK 만 성공이다. FAIL 이면 다시 하지 말고 까닭과 방의 글을 먼저 본다.
고치기 전 글과 실행 기록은 저장소 밖 ~/.local/state/kakaocli-skill/edit/ 에 남는다(권한 600, 위치는 KAKAO_EDIT_DIR).
열쇠·계정은 kakao_db.py 와 같이 환경변수나 KAKAO_ENV_FILE 에서 읽는다(KAKAO_USER_ID 필요).
"""
from __future__ import annotations

import argparse
import difflib
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import time
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kakao_db  # noqa: E402

PENDING = 9223372036854775807  # 보내는 중인 글의 임시 logId(INT64 최대)
DELETED = 16384  # 지운 글은 type 에 이 값이 더해진다
TEXT_TYPES = (1, 26)  # 26 = 답장으로 쓴 글
MAX_TEXT = 3900  # 카톡은 4,000자 안팎에서 자른다
MAX_AGE = 24 * 3600 - 60  # 보낸 지 24시간 안에만 고칠 수 있다고 알려져 있다
DB_WAIT = 15.0


def norm(s: object) -> str:
    return str(s or '').replace('\r\n', '\n').replace('\r', '\n')


def read(path: str) -> str:
    with open(path, encoding='utf-8') as f:
        return norm(f.read()).rstrip('\n')


def helper() -> str:
    """화면을 만지는 Swift 도우미. 소스가 바뀔 때만 다시 만든다."""
    src = os.path.join(HERE, 'kakao-edit-ax.swift')
    with open(src, 'rb') as f:
        tag = hashlib.sha256(f.read()).hexdigest()[:12]
    folder = os.path.expanduser('~/.cache/kakaocli-skill')
    exe = os.path.join(folder, f'kakao-edit-ax-{tag}')
    if not os.path.exists(exe):
        os.makedirs(folder, exist_ok=True)
        tmp = f'{exe}.{os.getpid()}'
        subprocess.run(['swiftc', '-O', src, '-o', tmp], check=True, stdout=sys.stderr)
        os.chmod(tmp, 0o700)
        os.replace(tmp, exe)
    return exe


def run_ax(exe: str, job: dict[str, Any]) -> dict[str, Any]:
    r = subprocess.run([exe], input=json.dumps(job), capture_output=True, text=True, timeout=150)
    out = json.loads(r.stdout)
    if not isinstance(out, dict) or 'ok' not in out or 'step' not in out:
        raise ValueError('결과 모양이 다르다')
    return out


class Room:
    def __init__(self, chat: int, post: int, me: str):
        self.chat, self.post_id, self.me = chat, post, me
        self.db, self.key = kakao_db.resolve(me)

    def q(self, sql: str) -> list[list[Any]]:
        return kakao_db.query_db(self.db, self.key, sql)

    def info(self) -> list[Any] | None:
        rows = self.q("SELECT coalesce(activeMembersCount,0),coalesce(chatName,'') "
                      f'FROM NTChatRoom WHERE chatId={self.chat}')
        return rows[0] if rows else None

    def post(self) -> list[Any] | None:
        """[보낸 사람, type, revision, sentAt, message]"""
        rows = self.q('SELECT CAST(authorId AS TEXT),type,coalesce(revision,0),sentAt,message FROM NTChatMessage '
                      f'WHERE chatId={self.chat} AND logId={self.post_id} LIMIT 1')
        return rows[0] if rows else None

    def copies(self, text: str) -> int:
        body = text.replace("'", "''")
        return int(self.q(f'SELECT count(DISTINCT logId) FROM NTChatMessage WHERE chatId={self.chat} '
                          f"AND message='{body}' AND type<{DELETED} AND logId<>{PENDING}")[0][0])

    def recent(self) -> dict[int, tuple[str, int]]:
        """최근 60개: logId → (보낸 사람, type)"""
        rows = self.q('SELECT CAST(logId AS TEXT),CAST(authorId AS TEXT),type FROM NTChatMessage '
                      f'WHERE chatId={self.chat} AND logId<>{PENDING} ORDER BY logId DESC LIMIT 60')
        return {int(r[0]): (str(r[1]), int(r[2])) for r in rows}


def refuse(room: Room, a: argparse.Namespace, new: str, base: str | None) -> tuple[str, dict[str, Any]]:
    """화면을 건드리기 전에 멈출 까닭('' 이면 진행)과, 진행할 때 쓸 값."""
    info = room.info()
    if not info:
        return 'ROOM_NOT_FOUND', {}
    if int(info[0]) != a.expect_members:
        return 'MEMBER_COUNT_DIFFERS', {'now': info[0]}
    title = a.window or info[1]
    if not title:
        return 'NO_TITLE', {'hint': '--window 로 창 제목을 준다'}
    row = room.post()
    if not row:
        return 'POST_NOT_FOUND', {}
    if str(row[0]) != room.me:
        return 'NOT_MY_POST', {}
    if int(row[1]) not in TEXT_TYPES:
        return 'NOT_A_TEXT_POST', {'type': row[1]}
    if time.time() - int(row[3]) > MAX_AGE:
        return 'OLDER_THAN_24H', {}
    orig = norm(row[4])
    if base is not None and base != orig.rstrip('\n'):
        return 'POST_CHANGED_SINCE_BASE', {}
    if new == orig:
        return 'NOTHING_TO_CHANGE', {}
    if room.copies(orig) != 1:
        return 'SAME_TEXT_ELSEWHERE', {}
    return '', {'title': title, 'orig': orig, 'revision': int(row[2])}


def side_effects(before: dict[int, tuple[str, int]], after: dict[int, tuple[str, int]],
                 me: str) -> tuple[list[int], list[int]]:
    """고치는 사이 새로 생긴 내 글(수정 대신 새 글로 나갔는지)과 지워진 글."""
    newest, oldest = max(before, default=0), min(after, default=0)
    mine = [i for i, (who, typ) in after.items() if i > newest and who == me and typ != 0]  # type 0 은 수정 기록
    gone = [i for i, (_, typ) in before.items() if typ < DELETED
            and (after[i][1] >= DELETED if i in after else i >= oldest)]
    return mine, gone


def show_change(orig: str, new: str) -> None:
    for line in list(difflib.unified_diff(orig.split('\n'), new.split('\n'), '지금 글', '새 글', lineterm='', n=1)):
        print(line)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='이미 보낸 내 글 하나를 「수정」으로 고친다(기본은 미리보기)')
    ap.add_argument('--chat-id', type=int, required=True)
    ap.add_argument('--post', type=int, required=True, metavar='logId', help='고칠 내 글')
    ap.add_argument('--expect-members', type=int, required=True, metavar='인원', help='사용자가 확인한 방 인원')
    ap.add_argument('--file', required=True, help='새 글 전체가 든 UTF-8 파일')
    ap.add_argument('--base', help='새 글을 만들 때 본 지금 글 파일. 다르면 멈춘다')
    ap.add_argument('--window', help='창 제목(기본은 DB의 방 이름)')
    how = ap.add_mutually_exclusive_group()
    how.add_argument('--apply', action='store_true', help='실제로 고친다(없으면 미리보기)')
    how.add_argument('--probe', action='store_true', help='수정 상태까지 열었다가 취소한다')
    how.add_argument('--menu-only', action='store_true', help='메뉴만 열었다 닫는다')
    a = ap.parse_args(argv)
    mode = 'apply' if a.apply else 'probe' if a.probe or a.menu_only else 'check'

    os.umask(0o077)
    log = os.path.expanduser(os.environ.get('KAKAO_EDIT_DIR') or '~/.local/state/kakaocli-skill/edit')
    os.makedirs(log, mode=0o700, exist_ok=True)
    start = time.time()

    def end(ok: bool, why: str, **more: Any) -> int:
        rec = {'at': time.strftime('%F %T'), 'chat': a.chat_id, 'post': a.post, 'mode': mode, 'ok': ok,
               'result': why, 'seconds': round(time.time() - start, 2), **more}
        with open(os.path.join(log, 'log.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        for k, v in more.items():
            if v not in (None, [], ''):
                print(f'{k}: {json.dumps(v, ensure_ascii=False)}')
        good = 'EDIT_OK' if mode == 'apply' else f'{why} 고치지 않았다'
        print((good if ok else f'FAIL {why}') + f" ({rec['seconds']}초)")
        return 0 if ok else 1

    with open(os.path.join(log, 'lock'), 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return end(False, 'ANOTHER_EDIT_RUNNING')
        try:
            new, base = read(a.file), read(a.base) if a.base else None
        except (OSError, UnicodeDecodeError) as e:
            return end(False, 'FILE_UNREADABLE', err=type(e).__name__)
        if not new.strip():
            return end(False, 'NEW_TEXT_EMPTY')
        if len(new.encode('utf-16-le')) // 2 > MAX_TEXT:
            return end(False, 'NEW_TEXT_TOO_LONG')
        me = str(kakao_db.env_val('KAKAO_USER_ID') or '')
        if not me:
            return end(False, 'NO_USER_ID')
        try:
            room = Room(a.chat_id, a.post, me)
            why, got = refuse(room, a, new, base)
            before = {} if why else room.recent()
        except RuntimeError as e:
            return end(False, 'DB', err=str(e))
        if why:
            return end(False, why, **got)
        try:
            exe = helper()
        except (OSError, subprocess.CalledProcessError) as e:
            return end(False, 'HELPER_BUILD_FAILED', err=type(e).__name__, hint='xcode-select --install')
        return edit(a, mode, room, exe, new, got, before, log, end)


def edit(a: argparse.Namespace, mode: str, room: Room, exe: str, new: str, got: dict[str, Any],
         before: dict[int, tuple[str, int]], log: str, end: Any) -> int:
    orig = got['orig']
    if mode == 'check':
        show_change(orig, new)
    if mode == 'apply':
        name = f"{a.post}_{time.strftime('%Y%m%d_%H%M%S')}_before.txt"
        with open(os.path.join(log, name), 'w', encoding='utf-8') as f:
            f.write(orig)
    try:
        ax = run_ax(exe, {'title': got['title'], 'members': a.expect_members, 'orig': orig, 'new': new,
                          'mode': mode, 'menuOnly': a.menu_only})
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return end(False, 'AX_NO_RESULT', err=type(e).__name__,
                   hint='「수정」 단추를 눌렀을 수도 있다. 다시 하지 말고 방의 글을 먼저 본다')
    try:
        if not ax.get('pressed'):
            now = room.post()
            if not now or norm(now[4]) != orig:
                return end(False, 'POST_CHANGED_MEANWHILE', ax=ax)
            # 누르지 않았으면 --apply 는 성공일 수 없다
            return end(bool(ax['ok']) and mode != 'apply', str(ax['step']), ax=ax)
        stop = time.time() + DB_WAIT
        while True:
            now = room.post()
            if now and norm(now[4]) == new and int(now[2]) > got['revision'] and int(now[1]) < DELETED:
                break
            if time.time() > stop:
                return end(False, 'NOT_IN_DB', ax=ax, hint='다시 누르지 말고 방의 글을 먼저 본다')
            time.sleep(0.05)
        time.sleep(0.3)
        mine, gone = side_effects(before, room.recent(), room.me)
    except RuntimeError as e:
        return end(False, 'DB_CHECK_FAILED', err=str(e), ax=ax, hint='다시 하지 말고 방의 글을 먼저 본다')
    if mine or gone:
        return end(False, 'EDITED_BUT_CHECK_ROOM', my_new_posts=mine, deleted=gone)
    if not ax['ok'] or any(ax.get('boxLeft') or []):
        return end(False, 'EDITED_BUT_BOX_NOT_CLEAN', ax=ax)
    return end(True, 'EDIT_OK', revision=int(now[2]))


if __name__ == '__main__':
    sys.exit(main())
