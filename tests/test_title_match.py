"""창·목록 이름 비교 시험. 카톡을 쓰지 않고, 스크립트의 비교 함수만 떼어 node로 돌린다.

이름 없는 단체방은 아카이브와 카톡 목록·창의 멤버 순서가 다를 수 있어 순서를 무시하고 비교한다.
멤버 묶음이 다르거나, 종류 말(오픈채팅·나와의 채팅)이 멤버처럼 섞이면 같다고 보지 않는다. 이름은 모두 지어낸 것이다.
"""
import json
import os
import re
import shutil
import subprocess
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts')
UI = ['kakao-send-ui.js', 'kakao-attach-ui.js', 'kakao-clip-ui.js', 'kakao-mention-ui.js', 'kakao-reply-ui.js', 'kakao-open-ui.js']


def read(name):
    with open(os.path.join(SCRIPTS, name), encoding='utf-8') as f:
        return f.read()


def functions(name, wanted):
    src = read(name)
    out = []
    for fn in wanted:
        m = re.search(r'^function %s\(.*?^}\n' % fn, src, re.S | re.M)
        if not m:
            m = re.search(r'^function %s\(.*\n' % fn, src, re.M)
        assert m, (name, fn)
        out.append(m.group(0))
    return '\n'.join(out)


def run_js(code, calls):
    prog = code + '\nconsole.log(JSON.stringify(%s));' % calls
    r = subprocess.run(['node', '-e', prog], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


@unittest.skipUnless(shutil.which('node'), 'node 필요')
class TitleMatchTest(unittest.TestCase):
    def test_same_title_ignores_member_order_only(self):
        cases = [
            ['가람, 나래, 다솜', '다솜, 가람, 나래', True],
            ['가람, 나래, 다솜', '가람,나래 ,다솜', True],
            ['가람, 나래, 다솜', '가람, 나래', False],
            ['가람, 나래, 다솜', '가람, 나래, 라온', False],
            ['독서 모임', '독서 모임', True],
            ['독서 모임', '모임 독서', False],
            ['가람, 나래', '가람 나래', False],
        ]
        calls = '[%s]' % ','.join('sameTitle(%s, %s)' % (json.dumps(a), json.dumps(b)) for a, b, _ in cases)
        for name in UI:
            got = run_js(functions(name, ['memberKey', 'sameTitle']), calls)
            self.assertEqual(got, [want for _, _, want in cases], name)

    def test_row_name_strips_the_kind_prefix_before_comparing(self):
        code = functions('kakao-open-ui.js', ['memberKey', 'sameTitle']) + '\n' + re.search(r'^const ROW_KIND = .*\n', read('kakao-open-ui.js'), re.M).group(0) + \
            functions('kakao-open-ui.js', ['sameRowName'])
        cases = [
            ['다솜, 가람, 나래', '가람, 나래, 다솜', True],
            ['오픈채팅, 독서 모임', '독서 모임', True],
            ['나와의 채팅, 가람', '가람', True],
            ['팀채팅, 독서 모임', '독서 모임', True],
            ['팀채팅, 독서 모임', '독서 모임 2', False],
            ['오픈채팅, 나래, 가람', '가람, 나래', True],
            # 종류 말은 멤버 이름으로 섞어 세지 않는다
            ['오픈채팅, 가람', '가람, 오픈채팅', False],
            ['가람, 나래', '가람, 나래, 다솜', False],
        ]
        calls = '[%s]' % ','.join('sameRowName(%s, %s)' % (json.dumps(a), json.dumps(b)) for a, b, _ in cases)
        self.assertEqual(run_js(code, calls), [want for _, _, want in cases])

    def test_row_needs_name_and_member_count(self):
        code = functions('kakao-open-ui.js', ['memberKey', 'sameTitle']) + '\n' + re.search(r'^const ROW_KIND = .*\n', read('kakao-open-ui.js'), re.M).group(0) + \
            functions('kakao-open-ui.js', ['sameRowName', 'rowMembers', 'judgeRow'])
        cases = [
            [['팀채팅, 독서 모임', '175명', '오전 9:00'], '독서 모임', 175, 'match'],
            [['독서 모임', '1,204명'], '독서 모임', 1204, 'match'],
            [['독서 모임', '12명'], '독서 모임', None, 'match'],
            [['독서 모임', '12명'], '독서 모임', 13, 'members'],
            [['독서 모임', '어제'], '독서 모임', 13, 'members'],
            [['가람', '어제'], '가람', 2, 'match'],
            # 처음 보는 종류 말은 그 방으로 확정하지 않고 후보로만 알린다
            [['새종류, 독서 모임', '175명'], '독서 모임', 175, 'kind'],
            # 「가람, 나래」 단체방을 「나래」 방으로 착각하지 않는다
            [['가람, 나래', '3명'], '나래', 3, 'kind'],
            [['가람, 나래', '3명'], '나래', 2, ''],
            [['다른 방', '175명'], '독서 모임', 175, ''],
            [[], '독서 모임', 175, ''],
        ]
        calls = '[%s]' % ','.join('judgeRow(%s, %s, %s)' % tuple(json.dumps(x) for x in c[:3]) for c in cases)
        self.assertEqual(run_js(code, calls), [c[3] for c in cases])

    def test_opening_does_not_depend_on_system_events(self):
        # System Events는 목록 분리 단추와 오픈프로필(via) 길에서만 쓴다
        src = re.sub(r'//.*', '', read('kakao-open-ui.js'))
        self.assertEqual(src.count("Application('System Events')"), 2)

    def test_window_lookup_refuses_two_matching_windows(self):
        for name in ['kakao-attach-ui.js', 'kakao-clip-ui.js', 'kakao-mention-ui.js', 'kakao-reply-ui.js']:
            src = read(name)
            self.assertIn("if (ws.length > 1) return done({ step: 'AMBIGUOUS_WINDOWS'", src, name)
            self.assertNotIn('x.name() === title', src, name)

    def test_near_miss_stops_unless_full_scan(self):
        src = read('kakao-open-ui.js')
        self.assertIn("guessed && !fullScan) { lap('find'); return done(why('NEAR_MISS'))", src)
        send = read('kakao-send.py')
        self.assertIn("'full' if a.full_scan else ''", send)


if __name__ == '__main__':
    unittest.main()
