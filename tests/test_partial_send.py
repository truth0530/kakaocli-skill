"""파일 여러 개를 하나씩 보내다 멈췄을 때 이미 나간 개수를 알리는지 본다. 카톡을 쓰지 않는다."""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
send = __import__('kakao-send')


class PartialSendTest(unittest.TestCase):
    def step(self, results, arrived):
        args = SimpleNamespace(paste=False, window='방')
        with mock.patch.object(send, 'osa', side_effect=results):
            return send.attach_ui(args, 'send', ['/tmp/1.pdf', '/tmp/2.pdf'], arrived)['step']

    def test_step_tells_how_many_already_went_out(self):
        ok, bad = {'ok': True, 'step': 'PRESSED'}, {'ok': False, 'step': 'USER_INPUT'}
        self.assertEqual(self.step([ok, dict(bad)], lambda n: True), 'USER_INPUT_AFTER_1')
        self.assertEqual(self.step([dict(bad)], lambda n: True), 'USER_INPUT')
        self.assertEqual(self.step([ok, dict(ok)], lambda n: True), 'PRESSED')


if __name__ == '__main__':
    unittest.main()
