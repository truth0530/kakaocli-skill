#!/usr/bin/env python3
"""방 하나의 정보를 한 번에 읽는다: 방 번호·창 제목·인원·안 읽은 글, 최근 대화, 낱말로 찾은 예전 대화.

사용: kakao-room.py <방 이름 | --chat-id ID> [-n 30] [--find <낱말>]... [--since YYYY-MM-DD] [--full] [--raw]
  <방 이름>  : 띄어쓰기·기호·이모지와 이름 뒤 숫자를 빼고 같은 방(「홍길동」이면 「홍 길동86」도), 없으면 낱말이 모두 든 방.
               둘 이상이면 이름이 똑같은 방이 있어도 고르지 않고, 마지막 글 날짜와 함께 후보만 보인다(종료 코드 3).
  -n         : 최근 글 수(기본 30, 0이면 최근 대화를 읽지 않는다).
  --find     : 최근 글보다 앞선 대화에서 이 낱말이 든 글(여러 번 쓰면 하나라도 든 글). 최대 20개, 최신 것부터 골라 시간순으로 보인다.
  --since    : --find를 이 날짜(KST) 뒤로만 찾는다.
  --full     : 글을 자르지 않는다(기본은 최근 글 500자, 찾은 글 200자).
  --raw      : 인증번호·비밀번호·토큰처럼 보이는 글도 가리지 않는다.
DB만 읽는다: 카톡 화면을 건드리지 않고, 창을 열지 않아 읽음 처리되지 않는다. 시각은 KST.
열쇠·DB 경로는 kakao_db.py와 같은 규칙(KAKAO_ENV_FILE 등). 나는 KAKAO_USER_ID로 가린다.
"""
from __future__ import annotations

import argparse
import datetime
import os
import plistlib
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kakao_db  # noqa: E402

PENDING = 9223372036854775807  # 보내는 중인 글의 임시 logId
KST = datetime.timezone(datetime.timedelta(hours=9))
TYPES = {2: '사진', 3: '동영상', 5: '음성', 6: '이모티콘', 12: '이모티콘', 18: '파일', 20: '이모티콘', 25: '이모티콘', 27: '사진 묶음', 71: '카드'}
# 가릴 것: 숫자만 있는 4~8자리 글(인증번호), 토큰 모양, 「비밀번호: 값」
SECRETS = [(re.compile(r'\A\s*\d{4,8}\s*\Z'), '[가림: 번호]'),
           (re.compile(r'\b(?:sk-|gh[pousr]_|github_pat_|xox[abprs]-|AKIA)[\w-]{8,}'), '[가림: 토큰]'),
           (re.compile(r'((?:비밀번호|비번|암호|인증\s*번호|인증\s*코드|password|passwd|pw|token|api[ _-]?key)\s*(?:는|은|[:=])\s*)\S+', re.I), r'\1[가림]')]


def nfc(s: object) -> str:
    return unicodedata.normalize('NFC', str(s))


def when(sent_at: object) -> str:
    return datetime.datetime.fromtimestamp(int(str(sent_at)), KST).strftime('%Y-%m-%d %H:%M:%S')


def mask(text: str) -> str:
    for pat, to in SECRETS:
        text = pat.sub(to, text)
    return text


def member_ids(hexed: str) -> list[int]:
    """NTChatRoom.displayMemberIds(이진 plist, 멤버 번호 배열)."""
    try:
        return [int(x) for x in plistlib.loads(bytes.fromhex(hexed))] if hexed else []
    except (ValueError, TypeError, plistlib.InvalidFileException):
        return []


def rooms(key: str, me: int = 0) -> list[dict]:
    """모든 방의 이름·인원·안 읽은 글·마지막 시각. 이름은 본창·창 제목에 보이는 것."""
    users: dict[int, str] = {}
    for uid, link, name in kakao_db.q(key, "SELECT userId, linkId, coalesce(nullif(displayName,''), nullif(friendNickName,''), "
                                           "nullif(nickName,''), '') FROM NTUser"):
        if name and (int(link or 0) == 0 or int(uid) not in users):
            users[int(uid)] = str(name)
    out = []
    for r in kakao_db.q(key, "SELECT r.chatId, coalesce(r.type,0), coalesce(r.vtype,0), coalesce(r.activeMembersCount,0), "
                             "coalesce(r.countOfNewMessage,0), coalesce(r.lastUpdatedAt,0), coalesce(r.directChatMemberUserId,0), "
                             "coalesce(r.linkId,0), hex(coalesce(r.displayMemberIds,'')), coalesce(r.chatName,''), "
                             "coalesce((SELECT content FROM NTChatMeta m WHERE m.chatId=r.chatId AND m.type=3 LIMIT 1),''), "
                             "coalesce((SELECT linkName FROM NTOpenLink o WHERE o.linkId=r.linkId LIMIT 1),'') "
                             "FROM NTChatRoom r WHERE coalesce(r.type,0) < 9999"):
        kind, direct, link = int(r[1]), int(r[6]), int(r[7])
        ids = member_ids(str(r[8]))
        members = ', '.join(users.get(i, '(?)') for i in ids)
        # chatName은 내가 이 방에 따로 붙인 이름이라 원래 방 이름(NTChatMeta type 3)보다 먼저다
        name = str(r[9]) or str(r[10]) or (users.get(direct, '') if direct else '') or (str(r[11]) if link > 0 else '') or members
        if kind == 5:
            name = users.get(me, '') or name  # 나와의 채팅 창 제목은 내 이름이다
        out.append({'id': int(r[0]), 'kind': '나와의 채팅' if kind == 5 else '오픈채팅' if link > 0 else '1:1' if direct else '단체',
                    'folder': bool(int(r[2])), 'members': int(r[3]), 'unread': int(r[4]), 'last': int(r[5]), 'name': nfc(name).strip()})
    return out


def plain(name: str) -> str:
    """견줄 때 쓰는 이름: 띄어쓰기·기호·이모지를 빼고 소문자로."""
    return ''.join(c for c in nfc(name).casefold() if c.isalnum())


def pick(all_rooms: list[dict], name: str) -> list[dict]:
    """이름이 같거나 띄어쓰기·기호·뒤 숫자만 다른 방들. 없으면 띄어 쓴 낱말이 모두 든 방들. 최근 순."""
    want = nfc(name).strip()
    if want in ('나와의 채팅', '나와의채팅'):
        return [r for r in all_rooms if r['kind'] == '나와의 채팅']
    key = lambda s: sorted(x.strip() for x in s.split(','))  # noqa: E731 — 이름 없는 단체방은 멤버 순서가 다를 수 있다
    all_rooms = [r for r in all_rooms if r['kind'] != '나와의 채팅']  # 내 이름과 같은 사람 방과 섞지 않는다
    base = plain(want)
    hits = [r for r in all_rooms if r['name'] == want or (',' in want and key(r['name']) == key(want))
            or (base and ',' not in r['name'] and base in (plain(r['name']), plain(r['name']).rstrip('0123456789')))]
    if not hits:
        words = want.casefold().split()
        hits = [r for r in all_rooms if words and all(w in r['name'].casefold() for w in words)]
    return sorted(hits, key=lambda r: -r['last'])


def similar(all_rooms: list[dict], room: dict) -> list[dict]:
    """고른 방 이름을 품은 다른 이름의 방 가운데 더 최근에 쓴 것(옛 방을 잘못 집지 않게 알린다)."""
    base = room['name'].casefold()
    hits = [x for x in all_rooms if len(base) >= 2 and x['name'] != room['name'] and x['kind'] != '1:1' and ',' not in x['name']
            and base in x['name'].casefold() and x['last'] > room['last']]
    return sorted(hits, key=lambda x: -x['last'])


def like(word: str) -> str:
    w = word.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_').replace("'", "''")
    return f"coalesce(message,'') LIKE '%{w}%' ESCAPE '\\'"


def show(rows: list, me: int, limit: int, raw: bool) -> None:
    for _log, sent_at, author, name, typ, text in rows:
        t = nfc(text)
        if t.startswith('{') and '"feedType"' in t[:200]:
            continue  # 수정·삭제·입퇴장 표식
        t = t if raw else mask(t)
        if limit and len(t) > limit:
            t = t[:limit] + f'…(모두 {len(t)}자)'
        what = TYPES.get(int(typ), '')
        print(f"[{when(sent_at)}] {'나' if int(author) == me else nfc(name)}: {f'({what}) ' if what else ''}{t}")


def main() -> int:
    ap = argparse.ArgumentParser(description='방 하나의 정보·최근 대화·예전 대화를 한 번에 읽는다(DB만, 창을 열지 않는다)')
    ap.add_argument('name', nargs='?', default='')
    ap.add_argument('--chat-id', type=int)
    ap.add_argument('-n', type=int, default=30)
    ap.add_argument('--find', action='append', default=[])
    ap.add_argument('--since', default='')
    ap.add_argument('--full', action='store_true')
    ap.add_argument('--raw', action='store_true')
    a = ap.parse_args()
    if not a.name.strip() and a.chat_id is None:
        ap.error('방 이름이나 --chat-id가 있어야 한다')
    since = 0
    if a.since:
        try:
            since = int(datetime.datetime.strptime(a.since, '%Y-%m-%d').replace(tzinfo=KST).timestamp())
        except ValueError:
            ap.error('--since는 YYYY-MM-DD')
    me = int(kakao_db.env_val('KAKAO_USER_ID') or 0)
    try:
        key = kakao_db.derive_key(me or None)
        every = rooms(key, me)
        hits = [r for r in every if r['id'] == a.chat_id] if a.chat_id is not None else pick(every, a.name)
        if not hits:
            print('FAIL ROOM_NOT_FOUND')
            return 1
        if len(hits) > 1:
            print(f'FAIL MANY_ROOMS {len(hits)}개 — 고르지 않았다. --chat-id로 다시 부른다')
            for r in hits[:15]:
                print(f"  chat_id={r['id']} 「{r['name']}」 {r['kind']} {r['members']}명, 마지막 글 {when(r['last'])}")
            return 3
        r = hits[0]
        same = [x for x in every if x['name'] == r['name'] and x['id'] != r['id'] and x['name']]
        print(f"방 「{r['name']}」 chat_id={r['id']} {r['kind']} {r['members']}명, 안 읽은 글 {r['unread']}, 마지막 글 {when(r['last'])}")
        if same:
            print(f"주의: 이름이 같은 방이 {len(same)}개 더 있다 — " + ', '.join(f"{x['id']}({x['kind']} {x['members']}명)" for x in same[:5]))
        near = similar(every, r) if a.chat_id is None else []
        if near:
            print('주의: 이름이 비슷하고 더 최근인 방이 있다 — ' + ', '.join(f"{x['id']}「{x['name']}」({x['members']}명)" for x in near[:5]))
        if r['folder']:
            print('주의: 묶음(조용한 채팅방 등) 안의 방이라 --open으로 열 수 없다')
        quoted = r['name'].replace("'", "'\\''")
        print(f"보낼 때: --window '{quoted}' --chat-id {r['id']} --expect-members {r['members']} --open"
              + (' --open-hint "badge me"' if r['kind'] == '나와의 채팅' else ''))
        cols = ("logId, sentAt, authorId, coalesce((SELECT coalesce(nullif(u.nickName,''), nullif(u.displayName,''), nullif(u.friendNickName,'')) "
                "FROM NTUser u WHERE u.userId=m.authorId LIMIT 1),'(?)'), type, coalesce(message,'')")
        base = f"FROM NTChatMessage m WHERE chatId={r['id']} AND logId<{PENDING}"
        recent = kakao_db.q(key, f'SELECT {cols} {base} ORDER BY logId DESC LIMIT {a.n}')[::-1] if a.n > 0 else []
        if recent:
            print(f'\n== 최근 글 {len(recent)}개')
            show(recent, me, 0 if a.full else 500, a.raw)
        if a.find:
            older = f' AND logId<{recent[0][0]}' if recent else ''
            found = kakao_db.q(key, f"SELECT {cols} {base}{older} AND sentAt>={since} AND ({' OR '.join(like(w) for w in a.find)}) "
                                    'ORDER BY logId DESC LIMIT 20')[::-1]
            print(f"\n== 예전 글에서 {' · '.join(a.find)}: {len(found)}개" + (' (최신 20개까지만)' if len(found) == 20 else ''))
            show(found, me, 0 if a.full else 200, a.raw)
    except RuntimeError as e:
        print(f'FAIL DB {e}')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
