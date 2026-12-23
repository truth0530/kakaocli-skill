"""kakao-room.py 시험: 방 이름 고르기, 가리기, 출력. DB는 가짜다 — 이름과 글은 모두 지어낸 것이다."""
import contextlib
import importlib.util
import io
import os
import plistlib
import sys
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts')
spec = importlib.util.spec_from_file_location('kakao_room', os.path.join(SCRIPTS, 'kakao-room.py'))
kr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kr)

ME = 1
USERS = [[1, 0, '나래'], [2, 0, '가람'], [3, 0, '다솜'], [3, 9, '다른 별명'],
         [4, 0, '라온'], [5, 0, '라 온86'], [6, 0, '마루(84)라온']]


def room(chat_id, kind=1, members=3, last=100, direct=0, link=0, ids=(), chat_name='', meta='', open_name='', vtype=0):
    packed = plistlib.dumps(list(ids), fmt=plistlib.FMT_BINARY).hex() if ids else ''
    return [chat_id, kind, vtype, members, 0, last, direct, link, packed, chat_name, meta, open_name]


ROOMS = [room(10, 0, 2, 500, direct=2), room(11, meta='독서 모임', last=400), room(12, ids=(3, 2), last=300),
         room(13, meta='원래 이름', chat_name='내가 붙인 이름'), room(14, 4, 30, link=7, open_name='열린 독서방'),
         room(15, 5, 1), room(16, meta='같은 이름', last=50), room(17, meta='같은 이름', last=60),
         room(18, meta='새 독서 모임', last=900),
         room(19, 0, 2, 20, direct=4), room(20, 0, 2, 800, direct=5), room(21, 0, 2, 990, direct=6),
         room(22, meta='봉사 1', last=5), room(23, meta='봉사 2', last=6), room(24, meta='🚨알림방🚨', last=7)]


def run(*args, messages=()):
    asked = []

    def q(_key, sql):
        asked.append(sql)
        if 'FROM NTUser' in sql and 'NTChatMessage' not in sql:
            return USERS
        if 'FROM NTChatRoom' in sql:
            return ROOMS
        return [list(m) for m in messages][::-1] if 'LIKE' not in sql else []
    out = io.StringIO()
    with mock.patch.object(sys, 'argv', ['kakao-room.py', *args]), mock.patch.object(kr.kakao_db, 'q', q), \
            mock.patch.object(kr.kakao_db, 'derive_key', return_value='k'), \
            mock.patch.object(kr.kakao_db, 'env_val', return_value=str(ME)), contextlib.redirect_stdout(out):
        rc = kr.main()
    return rc, out.getvalue(), asked


class RoomInfo(unittest.TestCase):
    def test_finds_each_kind_of_room_by_the_name_on_screen(self):
        for name, chat_id in (('가람', 10), ('독서 모임', 11), ('가람, 다솜', 12), ('내가 붙인 이름', 13), ('열린 독서방', 14),
                              ('나와의 채팅', 15), ('열린', 14)):
            rc, out, _ = run(name)
            self.assertEqual(rc, 0, out)
            self.assertIn(f'chat_id={chat_id} ', out)

    def test_own_chat_uses_my_name_as_the_window_title(self):
        out = run('나와의 채팅')[1]
        self.assertIn("--window '나래' --chat-id 15 --expect-members 1 --open --open-hint", out)
        self.assertEqual(run('나래')[0], 1)

    def test_does_not_choose_between_rooms_with_one_name(self):
        rc, out, asked = run('같은 이름')
        self.assertEqual(rc, 3)
        self.assertLess(out.index('chat_id=17'), out.index('chat_id=16'))
        self.assertFalse([s for s in asked if 'NTChatMessage' in s])
        self.assertIn('이름이 같은 방이 1개 더', run('--chat-id', '16')[1])

    def test_offers_rooms_whose_names_differ_only_by_spacing_or_trailing_digits(self):
        rc, out, asked = run('라온')
        self.assertEqual(rc, 3)
        self.assertLess(out.index('chat_id=20'), out.index('chat_id=19'))
        self.assertNotIn('chat_id=21', out)
        self.assertFalse([s for s in asked if 'NTChatMessage' in s])
        for name, chat_id in (('라온86', 20), ('봉사1', 22), ('봉사 2', 23), ('알림방', 24)):
            rc, out, _ = run(name)
            self.assertEqual(rc, 0, out)
            self.assertIn(f'chat_id={chat_id} ', out)

    def test_a_name_of_only_symbols_does_not_match_everything(self):
        self.assertEqual(run('🚨')[0], 0)
        self.assertEqual(run('🎈')[0], 1)

    def test_warns_about_a_newer_room_with_a_similar_name(self):
        self.assertIn('18「새 독서 모임」', run('독서 모임')[1])
        self.assertNotIn('비슷하고', run('새 독서 모임')[1])

    def test_unknown_room(self):
        self.assertEqual(run('없는 방')[:2], (1, 'FAIL ROOM_NOT_FOUND\n'))

    def test_masks_codes_and_shortens(self):
        rows = [[1, 0, 1, '나래', 1, '482913'], [2, 1, 2, '가람', 1, '비밀번호: abcd1234 입니다'], [3, 2, 2, '가람', 1, '가' * 600],
                [4, 3, 2, '가람', 0, '{"feedType":14,"logId":3}'], [5, 4, 2, '가람', 2, '사진']]
        _, out, _ = run('가람', messages=rows)
        for hidden in ('482913', 'abcd1234', 'feedType'):
            self.assertNotIn(hidden, out)
        for shown in ('나: [가림: 번호]', '비밀번호: [가림]', '(모두 600자)', '가람: (사진)'):
            self.assertIn(shown, out)
        self.assertIn('482913', run('가람', '--raw', messages=rows)[1])
        self.assertIn('가' * 600, run('가람', '--full', messages=rows)[1])

    def test_ordinary_numbers_stay(self):
        self.assertEqual(kr.mask('12월 23일 175명 참석, 010 번호는 없음'), '12월 23일 175명 참석, 010 번호는 없음')

    def test_search_words_are_literal(self):
        self.assertEqual(kr.like("100%'_"), "coalesce(message,'') LIKE '%100\\%''\\_%' ESCAPE '\\'")


if __name__ == '__main__':
    unittest.main()
