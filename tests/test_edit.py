"""보낸 글 수정(kakao-edit.py) 시험. 카톡 화면과 DB는 가짜로 바꾼다 — 아무것도 고치지 않는다. 글은 모두 지어낸 것이다."""
import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import time
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts')
spec = importlib.util.spec_from_file_location('kakao_edit', os.path.join(SCRIPTS, 'kakao-edit.py'))
ke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ke)

ROOM, ME, POST = 11, '7', 105
OLD, NEW = '모임 안내\n열 시 도서관', '모임 안내\n열한 시 도서관'


class FakeRoom:
    def __init__(self, **k):
        self.me, self.members, self.name = ME, 10, '독서 모임'
        self.row = [ME, 1, 0, int(time.time()) - 60, OLD]
        self.same, self.rows = 1, {100: ('8', 1), POST: (ME, 1)}
        self.__dict__.update(k)

    def info(self):
        return [self.members, self.name]

    def post(self):
        return self.row and list(self.row)

    def copies(self, _text):
        return self.same

    def recent(self):
        return dict(self.rows)


class EditTest(unittest.TestCase):
    def go(self, room, *extra, new=NEW, base=None, ax=None):
        self.jobs = []

        def fake_ax(_exe, job):
            self.jobs.append(job)
            if isinstance(ax, Exception):
                raise ax
            if ax:
                return ax(room, job)
            if job['mode'] != 'apply':
                return {'ok': True, 'step': 'CHECK_OK'}
            room.row[4], room.row[2] = job['new'], room.row[2] + 1
            return {'ok': True, 'step': 'PRESSED', 'pressed': True, 'boxLeft': [0]}

        with tempfile.TemporaryDirectory() as d:
            args = ['--chat-id', str(ROOM), '--post', str(POST), '--expect-members', '10', '--file', f'{d}/new.txt']
            for name, text in (('new', new), ('base', base)):
                if text is not None:
                    with open(f'{d}/{name}.txt', 'w', encoding='utf-8') as f:
                        f.write(text)
            if base is not None:
                args += ['--base', f'{d}/base.txt']
            out = io.StringIO()
            with mock.patch.dict(os.environ, {'KAKAO_EDIT_DIR': f'{d}/log', 'KAKAO_USER_ID': ME}), \
                    mock.patch.object(ke, 'Room', lambda *_: room), mock.patch.object(ke, 'helper', lambda: 'x'), \
                    mock.patch.object(ke, 'run_ax', fake_ax), mock.patch.object(ke, 'DB_WAIT', 0.1), \
                    contextlib.redirect_stdout(out):
                rc = ke.main(args + list(extra))
            self.saved = [open(f'{d}/log/{n}', encoding='utf-8').read()
                          for n in os.listdir(f'{d}/log') if n.endswith('_before.txt')]
        return rc, out.getvalue().strip().splitlines()[-1], out.getvalue()

    def refused(self, why, room=None, **k):
        rc, last, _ = self.go(room or FakeRoom(), '--apply', **k)
        self.assertEqual((rc, last.split()[:2]), (1, ['FAIL', why]))
        self.assertEqual(self.jobs, [], '멈출 때는 화면을 건드리지 않는다')

    def test_default_is_preview(self):
        rc, last, out = self.go(FakeRoom())
        self.assertEqual((rc, last.split()[0], self.jobs[0]['mode']), (0, 'CHECK_OK', 'check'))
        self.assertIn('-열 시 도서관', out)
        self.assertIn('+열한 시 도서관', out)

    def test_apply(self):
        rc, last, _ = self.go(FakeRoom(), '--apply', base=OLD + '\n')
        self.assertEqual((rc, last.split()[0], len(self.jobs)), (0, 'EDIT_OK', 1))
        self.assertEqual(self.saved, [OLD])

    def test_refusals_before_touching_screen(self):
        now = int(time.time())
        self.refused('MEMBER_COUNT_DIFFERS', FakeRoom(members=11))
        self.refused('NO_TITLE', FakeRoom(name=''))
        self.refused('POST_NOT_FOUND', FakeRoom(row=None))
        self.refused('NOT_MY_POST', FakeRoom(row=['8', 1, 0, now, OLD]))
        self.refused('NOT_A_TEXT_POST', FakeRoom(row=[ME, 2, 0, now, OLD]))
        self.refused('NOT_A_TEXT_POST', FakeRoom(row=[ME, 1 + ke.DELETED, 0, now, OLD]))
        self.refused('OLDER_THAN_24H', FakeRoom(row=[ME, 1, 0, now - 86400, OLD]))
        self.refused('SAME_TEXT_ELSEWHERE', FakeRoom(same=2))
        self.refused('POST_CHANGED_SINCE_BASE', base='다른 글')
        self.refused('NOTHING_TO_CHANGE', new=OLD)
        self.refused('NEW_TEXT_EMPTY', new=' \n')
        self.refused('NEW_TEXT_TOO_LONG', new='가' * 3901)

    def after_press(self, why, ax):
        rc, last, _ = self.go(FakeRoom(), '--apply', ax=ax)
        self.assertEqual((rc, last.split()[:2]), (1, ['FAIL', why]))
        self.assertEqual(len(self.jobs), 1, '실패해도 다시 하지 않는다')

    def test_failures_after_screen(self):
        def pressed(change=None, ok=True, box=0, edited=True):
            def ax(room, job):
                if edited:
                    room.row[4], room.row[2] = job['new'], 1
                if change:
                    change(room)
                return {'ok': ok, 'step': 'PRESSED', 'pressed': True, 'boxLeft': [box]}
            return ax
        self.after_press('NOT_IN_DB', pressed(edited=False))
        self.after_press('EDITED_BUT_CHECK_ROOM', pressed(lambda r: r.rows.update({106: (ME, 1)})))
        self.after_press('EDITED_BUT_CHECK_ROOM', pressed(lambda r: r.rows.update({100: ('8', 1 + ke.DELETED)})))
        self.after_press('EDITED_BUT_BOX_NOT_CLEAN', pressed(box=5))
        self.after_press('EDITED_BUT_BOX_NOT_CLEAN', pressed(ok=False))
        self.after_press('AX_NO_RESULT', subprocess.TimeoutExpired('x', 1))
        self.after_press('NO_EDIT_ITEM', lambda _r, _j: {'ok': False, 'step': 'NO_EDIT_ITEM'})
        self.after_press('CHECK_OK', lambda _r, _j: {'ok': True, 'step': 'CHECK_OK'})

        def changed(room, _job):
            room.row[4] = '사용자가 고친 글'
            return {'ok': False, 'step': 'TARGET_MOVED'}
        self.after_press('POST_CHANGED_MEANWHILE', changed)

    def test_others_posts_and_edit_record_are_fine(self):
        before = {100: ('8', 1), 105: (ME, 1)}
        after = {105: (ME, 1), 106: ('8', 1), 107: (ME, 0)}  # 100 은 최근 목록에서 밀려났다
        self.assertEqual(ke.side_effects(before, after, ME), ([], []))


if __name__ == '__main__':
    unittest.main()
