#!/usr/bin/env python3
"""단체방에 있는 한 사람에게 1:1로 글 하나를 보낸다. 1:1 방이 없으면 단체방 프로필에서 연다.

사용: kakao-dm.py --group-id <단체방 ID> --expect-members <단체방 인원> --name <카톡에 보이는 이름> --file <글 파일>
                  [--add-friend] [--phone-last4 1234] [--user-id N] [--look | --open-only | --send]
  (표시 없음)   : DB로만 확인한다. 화면을 건드리지 않는다.
  --look       : 프로필까지 열어 이름과 버튼만 읽는다(1:1 방이 없을 때). 누르지 않는다.
  --open-only  : 1:1 창까지만 열고 그대로 둔다. 글을 넣지 않는다. 빈 방은 창을 닫으면 사라진다.
  --send       : 연 창에 바로 한 번 보내고 DB로 확인한 뒤, 이 명령이 연 창을 닫는다.
  --add-friend : 친구가 아닐 때만 「친구 추가」를 한 번 누르는 것을 허락한다. 없으면 NOT_FRIEND로 멈춘다.
마지막 줄: CHECK_OK | LOOK_OK | OPEN_OK | SENT_OK … | FAIL <이유>(안 나감) | UNKNOWN <이유>(나갔을 수 있음, 다시 보내지 말 것).
종료 코드: 0 성공, 1 안 나감, 2 나갔을 수 있음. 한 번에 한 사람, 글 하나만 받는다.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kakao_db  # noqa: E402
from ui_lock import UiBusy, ui_lock  # noqa: E402

CACHE = os.path.expanduser('~/Library/Caches/kakaocli-skill')


def load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), os.path.join(HERE, name + '.py'))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ks = load('kakao-send')
kr = load('kakao-room')


class Stop(Exception):
    """보내기 전에 멈춤. 아무 글도 나가지 않았다."""


class Clock:
    def __init__(self) -> None:
        self.t, self.laps = time.monotonic(), {}  # type: float, dict[str, float]

    def lap(self, name: str) -> None:
        now = time.monotonic()
        self.laps[name] = round(now - self.t, 1)
        self.t = now


def find_person(key: str, group: int, name: str, user_id: int | None, last4: str) -> dict[str, Any]:
    """이 단체방에 있는 그 이름의 계정 하나. 둘 이상이거나 방에서 본 적이 없으면 멈춘다."""
    n = ks.sql_str(kr.nfc(name))
    rows = kakao_db.q(key, "SELECT userId, coalesce(nullif(displayName,''),nullif(nickName,''),''), coalesce(friendType,0), "
                           f"coalesce(phoneNumber,'') FROM NTUser WHERE linkId=0 AND {n} IN (displayName, nickName, friendNickName)")
    if user_id:
        rows = [r for r in rows if int(r[0]) == user_id]
    here = []
    for r in rows:
        uid = int(r[0])
        # 그 방에 글을 썼거나 입장 알림(feed)에 있는 계정만
        feed = ' OR '.join(f"message LIKE '%\"userId\":{uid}{end}%'" for end in (',', '}'))
        seen = kakao_db.q(key, f"SELECT count(*) FROM NTChatMessage WHERE chatId={group} AND (authorId={uid} OR (type=0 AND ({feed})))")
        if int(seen[0][0]):
            here.append(r)
    if len(here) != 1:
        raise Stop(f'PERSON_{"NOT_IN_GROUP" if not here else "NOT_UNIQUE"} 이 방에서 확인된 같은 이름 계정 {len(here)}개')
    uid, shown, friend, phone = here[0]
    digits = ''.join(c for c in str(phone) if c.isdigit())
    if last4 and digits and not digits.endswith(last4):
        raise Stop('PHONE_DIFFERS 카톡에 저장된 뒷번호가 다르다')
    phone_seen = '맞음' if last4 and digits else '카톡에 번호 없음' if last4 else '확인 안 함'
    return {'id': int(uid), 'name': kr.nfc(shown), 'friend': int(friend) == 1, 'phone': phone_seen}


def direct_room(key: str, uid: int) -> int:
    rows = kakao_db.q(key, f'SELECT chatId FROM NTChatRoom WHERE directChatMemberUserId={uid} AND coalesce(linkId,0)=0')
    if len(rows) > 1:
        raise Stop(f'MANY_DIRECT_ROOMS {len(rows)}개')
    return int(rows[0][0]) if rows else 0


def sent_before(key: str, me: int, text: str) -> str:
    """24시간 안에 어느 방에든 보낸 같은 글. 새 방은 아직 방 번호가 없어 모든 방을 본다."""
    rows = kakao_db.q(key, "SELECT chatId, sentAt, coalesce(message,'') FROM NTChatMessage "
                           f"WHERE authorId={me} AND sentAt>={int(time.time()) - ks.SAME_WINDOW} ORDER BY sentAt DESC")
    return next((ks.kst(r[1]) for r in rows if ks.same_text(r[2], text)), '')


def osa(script: str, *args: str) -> dict[str, Any]:
    return ks.osa(script, *args, timeout=30)


def titles() -> list[str]:
    res = osa('kakao-window-close.js', '', 'list')
    if not res.get('ok'):
        raise Stop(f"WINDOWS {res.get('step')}")
    return [str(t) for t in res['titles']]


def profile_tool() -> str:
    """Swift 화면 도구. 소스가 바뀌었을 때만 다시 컴파일한다."""
    src = os.path.join(HERE, 'kakao-profile-ui.swift')
    with open(src, 'rb') as f:
        exe = os.path.join(CACHE, 'kakao-profile-ui-' + hashlib.sha256(f.read()).hexdigest()[:12])
    if not os.path.exists(exe):
        os.makedirs(CACHE, exist_ok=True)
        r = subprocess.run(['swiftc', '-O', src, '-o', exe + '.tmp'], capture_output=True, text=True)
        if r.returncode:
            raise Stop('SWIFT_BUILD ' + r.stderr[:200])
        os.replace(exe + '.tmp', exe)
    return exe


def profile_ui(group: str, name: str, mode: str, add: bool) -> dict[str, Any]:
    """프로필 도구를 부른다. 알림 배너에 가렸고 아직 아무 버튼도 안 눌렀으면 배너를 닫고 다시 한다(최대 3번)."""
    exe, res = profile_tool(), {}  # type: str, dict[str, Any]
    for _ in range(3):
        try:
            r = subprocess.run([exe, group, name, mode, *(['add'] if add else [])], capture_output=True, text=True, timeout=100)
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except subprocess.TimeoutExpired:
            return {'ok': False, 'step': 'UI_TIMEOUT'}
        except (IndexError, json.JSONDecodeError):
            return {'ok': False, 'step': 'UI_ERROR'}
        print(json.dumps(res, ensure_ascii=False))
        if res.get('step') != 'COVERED' or res.get('addPressed') or res.get('chatPressed'):
            return res
        print('BANNER', json.dumps(osa('kakao-banner-close.js')))
        time.sleep(0.6)
    return res


def confirm(key: str, me: int, uid: int, text: str, top: int, wait: float = 15) -> tuple[str, str]:
    """새 방으로 나간 글을 DB에서 확인한다. ('ok'|'unknown', 설명)."""
    end, rows = time.monotonic() + wait, []  # type: float, list[list[Any]]
    while True:
        rows = [r for r in kakao_db.q(key, "SELECT m.chatId, m.logId, m.sentAt, coalesce(m.message,''), coalesce(r.directChatMemberUserId,0) "
                                           "FROM NTChatMessage m LEFT JOIN NTChatRoom r ON r.chatId=m.chatId "
                                           f"WHERE m.authorId={me} AND m.logId>{top} AND m.logId<{ks.PENDING}") if ks.same_or_start(r[3], text)]
        if (rows and all(int(r[4]) for r in rows)) or time.monotonic() >= end:
            break
        time.sleep(0.3)
    if not rows:
        return 'unknown', 'NOT_IN_DB'
    if len(rows) > 1:
        return 'unknown', f'SENT_MORE_THAN_ONCE {len(rows)}건'
    chat, log, at, body, who = rows[0]
    if int(who) != uid:
        return 'unknown', f'WRONG_PERSON 글은 나갔다(chat={chat} logId={log}) — 상대 계정이 다르거나 아직 모른다'
    if not ks.same_text(body, text):
        return 'unknown', f'CONTENT_MISMATCH 글은 나갔다(chat={chat} logId={log})'
    return 'ok', f'{ks.kst(at)} chat={chat} logId={log}'


def close(name: str) -> None:
    """창을 닫는다. 실패해도 보내기 결과를 덮지 않게 예외를 내지 않는다."""
    try:
        print('CLOSE', json.dumps(osa('kakao-window-close.js', name), ensure_ascii=False))
    except Exception as e:
        print('CLOSE 실패', type(e).__name__, e)


def new_room(a: argparse.Namespace, key: str, me: int, group: str, who: dict[str, Any], text: str, clock: Clock) -> tuple[int, str]:
    was = titles()
    if who['name'] in was:
        raise Stop('SAME_NAME_WINDOW 같은 이름 창이 이미 열려 있다')
    if group not in was:
        res = ks.open_window(argparse.Namespace(window=group, chat_id=a.group_id, open_hint='', full_scan=False))
        if not res.get('ok'):
            raise Stop(f"GROUP_WINDOW {res.get('step')}")
    clock.lap('group_window')
    opened = False
    try:
        res = profile_ui(group, who['name'], 'look' if a.look else 'open', a.add_friend)
        clock.lap('profile')
        if not res.get('ok'):
            raise Stop(f"PROFILE {res.get('step')}" + (' (친구 추가는 눌렀다)' if res.get('addPressed') else ''))
        if a.look:
            return 0, f"LOOK_OK friend={res.get('friend')}"
        opened = True
        if not res.get('empty'):
            raise Stop('NOT_EMPTY 새 방이 아니거나 창을 읽지 못했다')
        if a.open_only:
            opened = False  # 빈 방은 닫으면 사라지므로 열어 둔다
            return 0, 'OPEN_OK 창을 열어 두었다'
        # 창이 뜬 뒤, 누르기 직전에 한 번 더 본다
        if direct_room(key, who['id']) or sent_before(key, me, text):
            raise Stop('CHANGED 그 사이 방이나 같은 글이 생겼다')
        top = int(kakao_db.q(key, f'SELECT coalesce(max(logId),0) FROM NTChatMessage WHERE logId<{ks.PENDING}')[0][0])
        with tempfile.NamedTemporaryFile('w', suffix='.txt', encoding='utf-8') as f:
            f.write(text)
            f.flush()
            # 여기부터는 이미 눌렀을 수 있다. 어떤 예외든 「안 나감」으로 끝내지 않는다
            try:
                res = ks.ui(who['name'], f.name, 'send')
                print(json.dumps(res, ensure_ascii=False))
                clock.lap('send')
                dirty = res.get('step') in ks.DIRTY_STEPS
                if not res.get('ok') and not dirty:
                    raise Stop(str(res.get('step')))  # 누르기 전에 스스로 멈춘 단계(BOX_NOT_EMPTY 등)
                if dirty:
                    print(json.dumps(ks.ui(who['name'], f.name, 'clear'), ensure_ascii=False))
                state, note = confirm(key, me, who['id'], text, top)
            except Stop:
                raise
            except (Exception, KeyboardInterrupt) as e:
                state, note = 'unknown', f'{type(e).__name__} {e}'
        clock.lap('confirm')
        return (0, 'SENT_OK ' + note) if state == 'ok' else (2, 'UNKNOWN ' + note + ' — 다시 보내지 마라')
    finally:
        if opened:
            close(who['name'])
        if group not in was:
            close(group)
        clock.lap('close')


def old_room(a: argparse.Namespace, chat: int, title: str, path: str, clock: Clock) -> tuple[int, str]:
    """1:1 방이 이미 있으면 검증된 kakao-send.py에 맡긴다."""
    was = titles()
    cmd = [sys.executable, os.path.join(HERE, 'kakao-send.py'), '--window', title, '--chat-id', str(chat)]
    cmd += ['--open-only'] if a.open_only else ['--expect-members', '2', '--file', path, '--open', '--send']
    out = subprocess.run(cmd, capture_output=True, text=True).stdout.strip()
    print(out)
    clock.lap('send')
    end = out.splitlines()[-1] if out else 'FAIL NO_OUTPUT'
    if a.open_only:
        return (0, end) if end.startswith('OPEN_OK') else (1, end)
    if title not in was:
        close(title)
    clock.lap('close')
    if end.startswith('SENT_OK'):
        log = next((x.split('logId=')[1] for x in out.splitlines() if x.startswith('TEXT_OK')), '')
        return 0, f'{end} chat={chat} logId={log}'
    # 누른 뒤의 실패는 나갔을 수 있다. 끝 줄이 FAIL이 아니면 도중에 죽은 것이라 어디까지 갔는지 모른다
    maybe = any(w in out for w in ('PRESSED', 'TEXT_OK', 'NOT_IN_DB', *ks.DIRTY_STEPS)) or not out or not end.startswith('FAIL')
    return (2, 'UNKNOWN ' + end + ' — 다시 보내지 마라') if maybe else (1, end)


def run(a: argparse.Namespace, clock: Clock) -> tuple[int, str]:
    with open(a.file, encoding='utf-8') as f:
        text = f.read().rstrip('\n')
    if not text.strip():
        raise Stop('EMPTY_FILE')
    if ks.too_long(text):
        raise Stop('TOO_LONG')
    me = int(kakao_db.env_val('KAKAO_USER_ID') or 0)
    if not me:
        raise Stop('NO_USER_ID')
    key = kakao_db.derive_key(me)
    every = kr.rooms(key, me)
    group = next((r for r in every if r['id'] == a.group_id), None)
    if not group or group['kind'] != '단체':
        raise Stop('GROUP_NOT_FOUND 일반 단체방만 된다')
    if group['members'] != a.expect_members:
        raise Stop(f"MEMBER_COUNT_DIFFERS 확인한 인원 {a.expect_members}, 지금 {group['members']}")
    who = find_person(key, a.group_id, a.name, a.user_id, a.phone_last4)
    chat = direct_room(key, who['id'])
    again = sent_before(key, me, text)
    if again:
        raise Stop(f'ALREADY_SENT {again} 같은 글을 이미 보냈다')
    clock.lap('check')
    print(f"BEFORE_OK 친구={'예' if who['friend'] else '아니오'} 뒷번호={who['phone']} 1:1방={chat or '없음'} 글={len(text)}자")
    if not (a.look or a.open_only or a.send):
        return 0, 'CHECK_OK 보내지 않았다'
    if chat and a.look:
        return 0, 'LOOK_OK 1:1 방이 이미 있어 프로필을 열지 않았다'
    if chat:
        title = next(r['name'] for r in every if r['id'] == chat)
        return old_room(a, chat, title, a.file, clock)
    if not who['friend'] and not a.add_friend and not a.look:
        raise Stop('NOT_FRIEND --add-friend가 있어야 친구 추가를 누른다')
    return new_room(a, key, me, group['name'], who, text, clock)


def main() -> int:
    ap = argparse.ArgumentParser(description='단체방에 있는 한 사람에게 1:1로 글 하나를 보낸다')
    ap.add_argument('--group-id', type=int, required=True)
    ap.add_argument('--expect-members', type=int, required=True, help='사용자가 확인한 단체방 인원')
    ap.add_argument('--name', required=True, help='카톡에 보이는 이름')
    ap.add_argument('--file', required=True)
    ap.add_argument('--add-friend', action='store_true')
    ap.add_argument('--phone-last4', default='')
    ap.add_argument('--user-id', type=int)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--look', action='store_true')
    mode.add_argument('--open-only', action='store_true')
    mode.add_argument('--send', action='store_true')
    a = ap.parse_args()
    clock = Clock()
    try:
        if a.look or a.open_only or a.send:
            with ui_lock():
                clock.lap('lock')
                code, line = run(a, clock)
        else:
            code, line = run(a, clock)
    except (Stop, UiBusy, RuntimeError, OSError) as e:
        code, line = 1, f'FAIL {e}'
    print('TIME', json.dumps(clock.laps, ensure_ascii=False), '합계', round(sum(clock.laps.values()), 1))
    print(line)
    return code


if __name__ == '__main__':
    sys.exit(main())
