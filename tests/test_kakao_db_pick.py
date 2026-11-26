"""kakao_db의 DB 고르기 시험. 실제 카톡 DB를 쓰지 않고 가짜 파일과 가짜 열기 함수만 쓴다."""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
import kakao_db  # noqa: E402

OLD = 'a' * 78
NEW = 'b' * 78
OLD_KEY = '1' * 256
NEW_KEY = '2' * 256


def opener(table):
    """table: {파일 이름: 그 파일을 여는 열쇠}"""
    return lambda path, key: table.get(os.path.basename(path)) == key


class PickDbTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        now = time.time()
        for name, age in ((OLD, 86400), (NEW, 0)):
            p = os.path.join(self.dir, name)
            open(p, 'w').close()
            os.utime(p, (now - age, now - age))
        open(os.path.join(self.dir, NEW + '-wal'), 'w').close()
        open(os.path.join(self.dir, 'Emoticon'), 'w').close()
        self.old = os.path.join(self.dir, OLD)
        self.new = os.path.join(self.dir, NEW)
        self.opens = opener({OLD: OLD_KEY, NEW: NEW_KEY})

    def test_candidates_are_db_files_newest_first(self):
        self.assertEqual(kakao_db.db_candidates(self.dir), [self.new, self.old])

    def test_wal_write_counts_as_recent(self):
        now = time.time()
        os.utime(self.new, (now - 3 * 86400, now - 3 * 86400))
        self.assertEqual(kakao_db.db_candidates(self.dir)[0], self.new)

    def test_migrated_mac_env_pointing_at_old_db_is_overridden(self):
        db, key, note = kakao_db.pick_db(kakao_db.db_candidates(self.dir), NEW_KEY,
                                         self.old, OLD_KEY, self.opens)
        self.assertEqual((db, key), (self.new, NEW_KEY))
        self.assertIn('KAKAO_DB_PATH', note)

    def test_this_mac_key_never_falls_back_to_old_db(self):
        # 옛 DB가 더 최근에 손댄 것처럼 보여도, 이 맥 열쇠로 열리는 DB를 쓴다.
        now = time.time()
        os.utime(self.old, (now + 60, now + 60))
        db, key, _ = kakao_db.pick_db(kakao_db.db_candidates(self.dir), NEW_KEY, '', '', self.opens)
        self.assertEqual((db, key), (self.new, NEW_KEY))

    def test_matching_env_is_quiet(self):
        _, _, note = kakao_db.pick_db(kakao_db.db_candidates(self.dir), NEW_KEY,
                                      self.new, NEW_KEY, self.opens)
        self.assertEqual(note, '')

    def test_without_user_id_env_pair_is_used(self):
        db, key, _ = kakao_db.pick_db(kakao_db.db_candidates(self.dir), '', self.new, NEW_KEY, self.opens)
        self.assertEqual((db, key), (self.new, NEW_KEY))

    def test_env_key_alone_finds_its_db(self):
        db, _, _ = kakao_db.pick_db(kakao_db.db_candidates(self.dir), '', '', OLD_KEY, self.opens)
        self.assertEqual(db, self.old)

    def test_nothing_opens_is_an_error(self):
        with self.assertRaises(RuntimeError):
            kakao_db.pick_db(kakao_db.db_candidates(self.dir), '3' * 256, '', '', self.opens)


if __name__ == '__main__':
    unittest.main()
