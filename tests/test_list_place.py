"""본창 목록 줄 번호 짐작 시험. DB 대신 지어낸 방으로 센다."""
import argparse
import importlib.util
import os
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts')
spec = importlib.util.spec_from_file_location('kakao_send', os.path.join(SCRIPTS, 'kakao-send.py'))
ks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ks)

# chatId, type, pin, 안 읽음, 마지막 글 시각, 오픈채팅 — 최근 순으로 1(오픈) 2(일반) 3(오픈) 4(일반)
ROOMS = [[1, 4, -1, 0, 400, 1], [2, 1, -1, 0, 300, 0], [3, 4, -1, 0, 200, 1], [4, 1, -1, 0, 100, 0]]


def place(chat_id, split):
    is_open = next(r[5] for r in ROOMS if r[0] == chat_id)

    def q(_key, sql):
        if 'NTSetting' in sql:
            return split
        return [[is_open, 0, 7]] if 'WHERE chatId=' in sql else ROOMS
    with mock.patch.object(ks.kakao_db, 'env_val', return_value='k'), mock.patch.object(ks.kakao_db, 'q', q):
        return ks.list_place(argparse.Namespace(chat_id=chat_id))


class ListPlace(unittest.TestCase):
    def test_one_list_counts_every_room(self):
        self.assertEqual(place(4, [[0]]), ('chat', '3', False, '7'))
        self.assertEqual(place(3, [[0]]), ('open', '2', False, '7'))

    def test_split_lists_count_one_side(self):
        self.assertEqual(place(4, [[1]]), ('chat', '1', False, '7'))

    def test_missing_setting_tries_one_list_first(self):
        self.assertEqual(place(4, []), ('chat', '3,1', False, '7'))


if __name__ == '__main__':
    unittest.main()
