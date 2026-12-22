"""보내기 전 확인 시험: 창에 보이는 글과 DB 최근 글 맞춰 보기, 글자 수 한도. 카톡을 쓰지 않는다. 글은 모두 지어낸 것이다."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts')


def matches(want, seen):
    src = open(os.path.join(SCRIPTS, 'kakao-send-ui.js'), encoding='utf-8').read()
    fn = re.search(r'^function roomMatches\(.*?^}\n', src, re.S | re.M).group(0)
    prog = fn + '\nconsole.log(JSON.stringify(roomMatches(%s, %s)));' % (json.dumps(want), json.dumps(seen))
    return json.loads(subprocess.run(['node', '-e', prog], capture_output=True, text=True, check=True).stdout)


@unittest.skipUnless(shutil.which('node'), 'node 필요')
class RoomMatches(unittest.TestCase):
    def test_same_room(self):
        self.assertEqual(matches(['둘째 글', '첫 글'], ['예전 글', '첫 글', '둘째  글\n']), {'ok': True, 'hit': 2, 'of': 2})

    def test_one_common_word_is_not_enough(self):
        self.assertFalse(matches(['네', '내일 봬요', '자료 보냅니다'], ['네', '다른 방 글', '또 다른 글'])['ok'])

    def test_a_deleted_message_does_not_block(self):
        self.assertTrue(matches(['지운 글', '둘째', '첫째'], ['첫째', '둘째'])['ok'])

    def test_long_text_matches_by_its_start(self):
        long = '가나다라마바사아자차' * 10
        self.assertTrue(matches([long], [long[:60] + '…'])['ok'])
        self.assertFalse(matches([long], ['가나다라'])['ok'])

    def test_empty_window(self):
        self.assertFalse(matches(['글'], [])['ok'])


class TooLong(unittest.TestCase):
    def test_limit(self):
        spec = importlib.util.spec_from_file_location('kakao_send', os.path.join(SCRIPTS, 'kakao-send.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.too_long('가' * 3999 + '\n'), 0)
        self.assertEqual(mod.too_long('가' * 4001), 2)
        self.assertEqual(mod.too_long('🙂' * 2000), 1)


if __name__ == '__main__':
    unittest.main()
