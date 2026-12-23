"""보내기 전·후 안전 확인 시험. 카톡 화면과 DB는 가짜로 바꾼다 — 아무것도 보내지 않는다. 글은 모두 지어낸 것이다."""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts')
spec = importlib.util.spec_from_file_location('kakao_send', os.path.join(SCRIPTS, 'kakao-send.py'))
ks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ks)

ROOM, ME = 11, 7
BODY = '독서 모임 안내입니다. 이번 주 토요일 오전 열 시에 도서관 이층에서 모입니다.\n늦지 않게 와 주세요.'


class FakeKakao:
    """글 목록 하나로 DB와 전송 단추를 흉내 낸다. rows: [chatId, logId, sentAt, message]"""

    def __init__(self, members=10, rows=(), deliver=((ROOM, None),)):
        self.members, self.rows, self.deliver, self.calls = members, [list(r) for r in rows], deliver, []

    def q(self, _key, sql):
        if 'activeMembersCount' in sql:
            return [[self.members]]
        if 'max(logId)' in sql:
            return [[max([r[1] for r in self.rows if r[1] < ks.PENDING], default=0)]]
        if 'SELECT type' in sql:
            return []
        rows = self.rows
        if f'chatId={ROOM}' in sql:
            rows = [r for r in rows if r[0] == ROOM]
        if f'chatId<>{ROOM}' in sql:
            rows = [r for r in rows if r[0] != ROOM]
        m = re.search(r'logId>(\d+)', sql)
        rows = [r for r in rows if not m or r[1] > int(m.group(1))]
        m = re.search(r'logId<>(\d+)', sql)
        rows = [r for r in rows if not m or r[1] != int(m.group(1))]
        m = re.search(r'sentAt>=(\d+)', sql)
        rows = [r for r in rows if not m or r[2] >= int(m.group(1))]
        if sql.startswith('SELECT chatId, logId'):
            return [[r[0], r[1]] for r in rows]
        return [[r[1], r[2], r[3]] for r in rows]

    def ui(self, _title, path, mode, _recent=''):
        self.calls.append(mode)
        if mode == 'send':
            for n, (chat, text) in enumerate(self.deliver):
                with open(path, encoding='utf-8') as f:
                    self.rows.append([chat, 1000 + n, int(time.time()), text or f.read()])
        return {'ok': True, 'step': 'PRESSED' if mode == 'send' else 'ROOM_OK', 'boxAfter': 0}


def run(kakao, *args, body=BODY):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'm.txt')
        with open(p, 'w', encoding='utf-8') as f:
            f.write(body)
        out = io.StringIO()
        argv = ['kakao-send.py', '--window', '독서 모임', '--chat-id', str(ROOM), '--file', p, '--me', str(ME), *args]
        with mock.patch.object(sys, 'argv', argv), mock.patch.object(ks.kakao_db, 'q', kakao.q), \
                mock.patch.object(ks.kakao_db, 'derive_key', return_value='k'), \
                mock.patch.object(ks, 'ui', kakao.ui), contextlib.redirect_stdout(out):
            rc = ks.main()
    return rc, out.getvalue()


class SendChecks(unittest.TestCase):
    def test_normal_send_presses_once_and_confirms_one_copy(self):
        k = FakeKakao()
        rc, out = run(k, '--expect-members', '10', '--send')
        self.assertEqual((rc, k.calls), (0, ['send']), out)
        for want in ('BEFORE_OK members=10 same_text=0', 'CONTENT SAME', 'ONE_COPY', 'SENT_OK'):
            self.assertIn(want, out)

    def test_other_member_count_stops_before_the_screen(self):
        k = FakeKakao(members=11)
        rc, out = run(k, '--expect-members', '10', '--send')
        self.assertEqual((rc, k.calls), (1, []))
        self.assertIn('FAIL MEMBER_COUNT_DIFFERS', out)

    def test_same_text_already_sent_stops(self):
        now = int(time.time())
        for old in (BODY, BODY + '\n', BODY[:45] + ' 뒤만 고친 글'):
            k = FakeKakao(rows=[[ROOM, 5, now - 600, old]])
            rc, out = run(k, '--send')
            self.assertEqual((rc, k.calls), (1, []), old)
            self.assertIn('FAIL ALREADY_SENT', out)

    def test_text_still_being_sent_counts_as_sent(self):
        k = FakeKakao(rows=[[ROOM, ks.PENDING, int(time.time()), BODY]])
        self.assertEqual((run(k, '--send')[0], k.calls), (1, []))

    def test_other_room_old_or_allowed_duplicates_do_not_stop(self):
        now = int(time.time())
        for rows, args in (([[99, 5, now - 600, BODY]], ()), ([[ROOM, 5, now - 25 * 3600, BODY]], ()),
                           ([[ROOM, 5, now - 600, BODY]], ('--allow-duplicate',))):
            k = FakeKakao(rows=rows)
            rc, out = run(k, '--send', *args)
            self.assertEqual((rc, k.calls), (0, ['send']), out)

    def test_short_text_needs_to_be_identical(self):
        self.assertTrue(ks.same_or_start('네', '네\n'))
        self.assertFalse(ks.same_or_start('네', '네 알겠습니다'))

    def test_second_copy_after_sending_is_reported(self):
        for extra in ((ROOM, None), (99, None)):
            rc, out = run(FakeKakao(deliver=((ROOM, None), extra)), '--send')
            self.assertEqual(rc, 1)
            self.assertIn('FAIL SENT_MORE_THAN_ONCE', out)

    def test_changed_or_misdelivered_text_still_fails(self):
        rc, out = run(FakeKakao(deliver=((ROOM, BODY[:50]),)), '--send')
        self.assertEqual(rc, 1)
        self.assertIn('FAIL CONTENT_MISMATCH', out)

    def test_check_never_types_or_presses(self):
        k = FakeKakao()
        rc, out = run(k, '--expect-members', '10', '--check')
        self.assertEqual((rc, k.calls), (0, ['check']))
        self.assertIn('CHECK_OK', out)


@unittest.skipUnless(shutil.which('node'), 'node 필요')
class ReadsNewestFirst(unittest.TestCase):
    def last(self, rows, want):
        with open(os.path.join(SCRIPTS, 'kakao-send-ui.js'), encoding='utf-8') as f:
            src = f.read()
        fns = ''.join(re.search(r'^function %s\(.*?^}\n' % n, src, re.S | re.M).group(0) for n in ('roomMatches', 'lastTexts'))
        prog = '''let read = 0; const sameTitle = (a, b) => a === b; const $ = { AXUIElementCreateApplication: () => app };
const el = (role, kids, value) => ({ AXRole: role, AXChildren: kids || [], AXValue: value });
const table = el('AXTable'); table.AXRows = %s.map((t) => { const r = el('AXRow'); Object.defineProperty(r, 'AXChildren', { get() { read++; return [el('AXTextArea', [], t)]; } }); return r; });
const win = el('AXWindow', [el('AXScrollArea', [table])]); win.AXTitle = 'w'; const app = { AXWindows: [win] };
const axArr = (e, a) => e[a] || []; const axStr = (e, a) => e[a] === undefined ? null : e[a];
%s
const want = %s; const got = lastTexts(1, 'w', (s) => roomMatches(want, s).ok);
console.log(JSON.stringify([roomMatches(want, got).ok, read]));''' % (json.dumps(rows), fns, json.dumps(want))
        return json.loads(subprocess.run(['node', '-e', prog], capture_output=True, text=True, check=True).stdout)

    def test_stops_when_half_match_and_reads_all_when_not(self):
        rows = ['글 %d' % i for i in range(60)]
        newest = rows[::-1][:8]
        self.assertEqual(self.last(rows, newest), [True, 4])
        self.assertEqual(self.last(rows, ['다른 방 글 %d' % i for i in range(8)]), [False, 40])


if __name__ == '__main__':
    unittest.main()
