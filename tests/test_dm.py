"""단체방 프로필에서 1:1로 보내기(kakao-dm.py) 시험. 카톡 화면과 DB는 가짜다 — 아무것도 보내지 않는다. 이름·글은 지어낸 것이다."""
import argparse
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts')
sys.path.insert(0, SCRIPTS)
spec = importlib.util.spec_from_file_location('kakao_dm', os.path.join(SCRIPTS, 'kakao-dm.py'))
dm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dm)
import ui_lock  # noqa: E402

GROUP, UID, ME, NEW = 11, 101, 7, 900
NAME, TITLE = '가나다', '독서 모임'
BODY = '가나다 님, 안녕하세요. 이번 주 독서 모임은 토요일 오전 열 시에 도서관 이층에서 모입니다.\n\n늦지 않게 와 주세요.'


class Fake:
    """DB 한 벌과 화면. sent: [chatId, logId, sentAt, 글, 상대]"""

    def __init__(self, people=((UID, NAME, 1, ''),), in_group=(UID,), direct=0, sent=(), members=5, step='PRESSED', ok=True,
                 deliver=((NEW, UID, None),), profile=None, wins=('카카오톡',)):
        self.people, self.in_group, self.direct, self.members = people, in_group, direct, members
        self.sent, self.step, self.ok, self.deliver = [list(s) for s in sent], step, ok, deliver
        self.profile = profile or {'ok': True, 'step': 'OPENED', 'empty': True}
        self.wins, self.pressed, self.closed, self.modes = list(wins), 0, [], []

    def q(self, _key, sql):
        if 'FROM NTUser' in sql:
            return [list(p) for p in self.people]
        if 'count(*)' in sql:
            return [[int(any(f'authorId={u} ' in sql for u in self.in_group))]]
        if 'FROM NTChatRoom WHERE directChat' in sql:
            return [[self.direct]] if self.direct else []
        if 'max(logId)' in sql:
            return [[max([s[1] for s in self.sent], default=0)]]
        if 'm.logId>' in sql:
            top = int(sql.split('m.logId>')[1].split()[0])
            return [s for s in self.sent if s[1] > top]
        if 'sentAt>=' in sql:
            return [[s[0], s[2], s[3]] for s in self.sent]
        raise AssertionError(sql)

    def ui(self, _title, path, mode, recent=''):
        self.modes.append(mode)
        if mode != 'send':
            return {'ok': True, 'step': 'CLEARED'}
        with open(path, encoding='utf-8') as f:
            text = f.read()
        self.pressed += 1
        for chat, who, other in self.deliver:
            self.sent.append([chat, 1000 + len(self.sent), int(time.time()), other or text, who])
        return {'ok': self.ok, 'step': self.step}

    def rooms(self, _key, _me=0):
        out = [{'id': GROUP, 'kind': '단체', 'members': self.members, 'name': TITLE}]
        return out + ([{'id': self.direct, 'kind': '1:1', 'members': 2, 'name': NAME}] if self.direct else [])

    def close(self, name):
        self.closed.append(name)


class Dm(unittest.TestCase):
    def go(self, fake, *flags, wait=0.0):
        real = dm.confirm
        with tempfile.NamedTemporaryFile('w', suffix='.txt', encoding='utf-8') as f, tempfile.TemporaryDirectory() as d:
            f.write(BODY + '\n')
            f.flush()
            argv = ['kakao-dm.py', '--group-id', str(GROUP), '--expect-members', '5', '--name', NAME, '--file', f.name, *flags]
            out = io.StringIO()
            self.profile = mock.Mock(return_value=fake.profile)
            self.group = mock.Mock(return_value={'ok': True, 'step': 'OPENED'})
            with mock.patch.object(sys, 'argv', argv), mock.patch.dict(os.environ, {'KAKAO_UI_LOCK': os.path.join(d, 'l')}), \
                    mock.patch.object(dm.kakao_db, 'q', fake.q), mock.patch.object(dm.kakao_db, 'env_val', lambda _n: str(ME)), \
                    mock.patch.object(dm.kakao_db, 'derive_key', lambda _m: 'k'), mock.patch.object(dm.kr, 'rooms', fake.rooms), \
                    mock.patch.object(dm.ks, 'ui', fake.ui), mock.patch.object(dm, 'titles', lambda: list(fake.wins)), \
                    mock.patch.object(dm.ks, 'open_window', self.group), mock.patch.object(dm, 'close', fake.close), \
                    mock.patch.object(dm, 'confirm', lambda *a: real(*a, wait=wait)), \
                    mock.patch.object(dm, 'profile_ui', self.profile), contextlib.redirect_stdout(out):
                code = dm.main()
        return code, out.getvalue().strip().splitlines()[-1]

    def test_default_only_checks(self):
        f = Fake()
        code, line = self.go(f)
        self.assertEqual((code, f.pressed, self.profile.called, self.group.called), (0, 0, False, False))
        self.assertTrue(line.startswith('CHECK_OK'))

    def test_new_room_sends_once_and_closes(self):
        f = Fake()
        code, line = self.go(f, '--send')
        self.assertEqual((code, f.pressed, f.closed), (0, 1, [NAME, TITLE]))
        self.assertTrue(line.startswith('SENT_OK') and f'chat={NEW}' in line, line)
        self.assertEqual(f.sent[0][3], BODY)

    def test_group_window_left_open_if_it_was_open(self):
        f = Fake(wins=('카카오톡', TITLE))
        self.go(f, '--send')
        self.assertEqual((f.closed, self.group.called), ([NAME], False))

    def test_open_only_keeps_window_and_types_nothing(self):
        f = Fake()
        code, line = self.go(f, '--open-only')
        self.assertEqual((code, f.modes, f.closed), (0, [], [TITLE]))
        self.assertTrue(line.startswith('OPEN_OK'))

    def test_stops_before_send(self):
        cases = {
            'MEMBER_COUNT_DIFFERS': Fake(members=6),
            'PERSON_NOT_IN_GROUP': Fake(in_group=()),
            'PERSON_NOT_UNIQUE': Fake(people=((UID, NAME, 1, ''), (102, NAME, 1, '')), in_group=(UID, 102)),
            'ALREADY_SENT': Fake(sent=[(5, 1, int(time.time()), BODY, 3)]),
            'NOT_FRIEND': Fake(people=((UID, NAME, -1, ''),)),
            'SAME_NAME_WINDOW': Fake(wins=('카카오톡', NAME)),
            'NOT_EMPTY': Fake(profile={'ok': True, 'step': 'OPENED', 'empty': False}),
            'ADD_UNCONFIRMED': Fake(profile={'ok': False, 'step': 'ADD_UNCONFIRMED', 'addPressed': True}),
        }
        for why, f in cases.items():
            with self.subTest(why):
                code, line = self.go(f, '--send')
                self.assertEqual((code, f.pressed), (1, 0))
                self.assertTrue(line.startswith('FAIL') and why in line, line)

    def test_same_name_outside_group_is_ignored(self):
        f = Fake(people=((UID, NAME, 1, ''), (102, NAME, 1, '')))
        self.assertEqual(self.go(f, '--send')[0], 0)

    def test_phone(self):
        f = Fake(people=((UID, NAME, 1, '01000001234'),))
        self.assertEqual(self.go(f, '--phone-last4', '1234')[0], 0)
        self.assertIn('PHONE_DIFFERS', self.go(f, '--send', '--phone-last4', '9999')[1])
        self.assertEqual(f.pressed, 0)

    def test_add_friend_only_when_allowed(self):
        f = Fake(people=((UID, NAME, -1, ''),))
        self.assertEqual(self.go(f, '--send', '--add-friend')[0], 0)
        self.assertEqual(self.profile.call_args.args, (TITLE, NAME, 'open', True))

    def test_unclear_after_press_is_unknown(self):
        cases = {
            'NOT_IN_DB': Fake(deliver=()),
            'WRONG_PERSON': Fake(deliver=((NEW, 555, None),)),
            'SENT_MORE_THAN_ONCE': Fake(deliver=((NEW, UID, None), (NEW, UID, None))),
            'CONTENT_MISMATCH': Fake(deliver=((NEW, UID, BODY[:45]),)),
        }
        for why, f in cases.items():
            with self.subTest(why):
                code, line = self.go(f, '--send')
                self.assertEqual((code, f.pressed), (2, 1))
                self.assertTrue(line.startswith('UNKNOWN') and why in line and '다시 보내지 마라' in line, line)

    def test_exception_after_press_is_unknown(self):
        def ui_raises(fake):
            real = fake.ui

            def ui(*args):
                real(*args)
                raise OSError('화면 도구가 죽었다')
            fake.ui = ui

        def clear_raises(fake):
            real = fake.ui
            fake.ok, fake.step = False, 'AX_ERROR'

            def ui(title, path, mode, recent=''):
                if mode == 'clear':
                    raise OSError('지우기 실패')
                return real(title, path, mode)
            fake.ui = ui

        def db_raises(error):
            def patch(fake):
                real = fake.q

                def q(key, sql):
                    if 'm.logId>' in sql:
                        raise error
                    return real(key, sql)
                fake.q = q
            return patch

        cases = {'ui': ui_raises, 'clear': clear_raises, 'db': db_raises(RuntimeError('DB 잠김')),
                 'db_value': db_raises(ValueError('모양이 다르다')), 'interrupt': db_raises(KeyboardInterrupt())}
        for why, patch in cases.items():
            with self.subTest(why):
                f = Fake()
                patch(f)
                code, line = self.go(f, '--send')
                self.assertEqual((code, f.pressed, f.closed), (2, 1, [NAME, TITLE]))
                self.assertTrue(line.startswith('UNKNOWN') and '다시 보내지 마라' in line, line)

    def test_exception_before_press_is_fail(self):
        f = Fake()
        real = f.q

        def q(key, sql):
            if 'max(logId)' in sql:
                raise RuntimeError('DB 잠김')
            return real(key, sql)
        f.q = q
        code, line = self.go(f, '--send')
        self.assertEqual((code, f.pressed), (1, 0))
        self.assertTrue(line.startswith('FAIL'), line)

    def test_close_error_does_not_hide_result(self):
        with mock.patch.object(dm, 'osa', side_effect=OSError('x')), contextlib.redirect_stdout(io.StringIO()):
            dm.close(NAME)

    def test_ui_error_but_delivered_is_ok(self):
        f = Fake(ok=False, step='AX_ERROR')
        self.assertEqual((self.go(f, '--send')[0], f.modes), (0, ['send', 'clear']))

    def test_box_not_empty_is_fail_and_not_cleared(self):
        f = Fake(ok=False, step='BOX_NOT_EMPTY', deliver=())
        code, line = self.go(f, '--send')
        self.assertEqual((code, f.modes), (1, ['send']))
        self.assertIn('BOX_NOT_EMPTY', line)

    def old(self, out):
        f = Fake(direct=77)
        with mock.patch.object(dm.subprocess, 'run', return_value=argparse.Namespace(stdout=out)) as run:
            code, line = self.go(f, '--send')
        return code, line, run.call_args.args[0], f

    def test_existing_room_uses_kakao_send(self):
        code, line, cmd, f = self.old('TEXT_OK 2026-01-01 10:00:00 logId=5\nSENT_OK 2026-01-01 10:00:00\n')
        self.assertEqual((code, cmd[cmd.index('--chat-id') + 1], f.pressed), (0, '77', 0))
        self.assertIn('--send', cmd)
        self.assertTrue(line.endswith('chat=77 logId=5'), line)
        self.assertFalse(self.profile.called)

    def test_existing_room_failures(self):
        self.assertEqual(self.old('BEFORE_OK\nFAIL ROOM_MISMATCH\n')[0], 1)
        self.assertEqual(self.old('{"step": "PRESSED"}\nFAIL NOT_IN_DB\n')[0], 2)
        self.assertEqual(self.old('')[0], 2)
        self.assertEqual(self.old('BEFORE_OK members=2 same_text=0\n')[0], 2)  # 끝 줄 없이 죽음


class Banner(unittest.TestCase):
    def runs(self, *outs):
        with mock.patch.object(dm, 'profile_tool', return_value='x'), mock.patch.object(dm.time, 'sleep'), \
                mock.patch.object(dm, 'osa', return_value={'closed': 1}) as osa, contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(dm.subprocess, 'run', side_effect=[argparse.Namespace(stdout=o) for o in outs]) as run:
            return dm.profile_ui(TITLE, NAME, 'open', True)['step'], run.call_count, osa.call_count

    def test_retry_only_before_any_press(self):
        self.assertEqual(self.runs('{"ok":false,"step":"COVERED"}', '{"ok":true,"step":"OPENED"}'), ('OPENED', 2, 1))
        self.assertEqual(self.runs('{"ok":false,"step":"COVERED","addPressed":true}'), ('COVERED', 1, 0))
        self.assertEqual(self.runs('{"ok":false,"step":"ADD_UNCONFIRMED","addPressed":true}'), ('ADD_UNCONFIRMED', 1, 0))


class Lock(unittest.TestCase):
    def test_second_waits_then_stops_and_child_passes(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'KAKAO_UI_LOCK': os.path.join(d, 'l')}):
            with ui_lock.ui_lock():
                with ui_lock.ui_lock(0):
                    pass  # 잠근 쪽의 자식은 그대로 지나간다
                with mock.patch.dict(os.environ):
                    del os.environ[ui_lock.HELD]
                    with self.assertRaises(ui_lock.UiBusy), ui_lock.ui_lock(0):
                        pass
            with ui_lock.ui_lock(0):
                pass


if __name__ == '__main__':
    unittest.main()
