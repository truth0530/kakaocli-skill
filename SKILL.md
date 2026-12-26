---
name: kakaocli-skill
description: "macOS kakaocli로 카카오톡 로컬 DB의 대화를 검색·조회·읽기. 톡방·오픈채팅 검색, 보낸 사람 이름 붙이기, kakaocli 인증 실패(auth·PRAGMA key), 느린 조회, 답장 대상 판정(threadId), 카톡 보내기·답장·사진(kakao-send.py), 이미 보낸 내 글 수정(kakao-edit.py)에 쓴다."
---

# kakaocli 인증

> **본인 책임으로 쓴다.** 카카오가 공식 지원하지 않는 방법(로컬 DB 복호화, 손쉬운 사용으로 화면 조작)이다. 결과는 사용자 본인 책임이다.
> 카톡 메시지 서버와 직접 통신하지 않는다: 읽기는 이 맥의 DB 파일만, 보내기는 진짜 카톡 앱 입력칸에 넣고 전송 단추를 누른다. LOCO 프로토콜을 흉내 내지 않으므로(알려진 정지 경험담은 그 경우다) 서버가 이 방식을 따로 알아챌 길은 사실상 없다고 본다. 남는 위험은 사람에게도 같은 스팸 기준(짧은 시간에 같은 글을 많이)이다 — 자동 반복 전송을 만들지 않는다.
> 대화에는 상대방의 개인정보가 들어 있다. 필요한 만큼만 읽고, 밖으로 옮기거나 공개할 때 주의한다.

kakaocli는 카카오톡의 암호화된 로컬 SQLite(SQLCipher)를 읽는다. 키는 **기기 UUID + 카카오 user ID**에서 유도되는데, **user ID 자동탐지가 깨져 있다.** 그걸 우회하는 게 이 문서의 전부다.

전제: macOS, 카카오톡 데스크톱 설치·로그인 상태, python3 3.9 이상. 읽기 명령은 카카오톡 창이 떠 있지 않아도 된다. 아래 `scripts/...` 명령은 이 스킬 폴더에서 실행한다.

---

## 1. 설치와 권한

```bash
brew install silver-flight-group/tap/kakaocli
```

sqlcipher를 함께 깔고 소스에서 빌드한다.

**시스템 설정 > 개인정보 보호 및 보안**에서 터미널 앱에 권한을 준다:

- **전체 디스크 접근** — 모든 명령에 필요
- **손쉬운 사용** — `send`, `inspect`, 보내기 스크립트(§8)에만 필요

권한 부여는 사용자가 직접 해야 한다. 에이전트가 대신 켤 수 없다.

---

## 2. `kakaocli auth`는 실패한다 — 정상이다

```
User ID: auto-detection failed
  Candidates from AlertKakaoIDsList: 25411718, 344940307, 388584983, 366369712
No candidate user ID produced a valid key.
```

**후보 4개는 누구 기기에서나 똑같이 나온다.** 시스템/알림 발신자 ID라서 그렇다. 하나씩 `--user-id`로 넣어봐야 전부 실패한다.

업스트림 이슈: [#14](https://github.com/silver-flight-group/kakaocli/issues/14) (증상 전반), [#4](https://github.com/silver-flight-group/kakaocli/issues/4) (브루트포스 타임아웃이 짧다 — 근본 원인), [#16](https://github.com/silver-flight-group/kakaocli/issues/16) (20억까지 뒤져도 못 찾은 사례, closed)

`status`가 `App installed: No`라고 해도 무시한다. 한국어 환경은 앱 이름이 `/Applications/카카오톡.app`인데 코드가 `KakaoTalk.app` 경로를 하드코딩해서 그렇다. 나머지는 전부 번들 ID(`com.kakao.KakaoTalkMac`)로 찾으므로 조회에는 영향이 없다. 영향받는 건 이 표시 한 줄과, 카카오톡이 꺼져 있을 때 `send`가 자동 실행해주는 `launch()`뿐이다. 올려둔 이슈: [#22](https://github.com/silver-flight-group/kakaocli/issues/22)

**앱 이름을 바꾸지 말 것.** 앱 업데이트가 원래 이름으로 재설치해 두 벌이 남는다. 자동 실행이 꼭 필요하면 심볼릭 링크로 우회한다: `sudo ln -s /Applications/카카오톡.app /Applications/KakaoTalk.app`

---

## 3. user ID 복구 — 브루트포스

`DeviceInfo.swift`의 Strategy 3은 plist에 있는 `DESIGNATEDFRIENDSREVISION:<sha512hex>` 키에서 `sha512(str(userId))`의 원본을 0~10억 범위로 되찾으려 한다. 로직은 맞는데 **싱글스레드 + 10초 타임아웃**이라 도달 전에 포기한다.

멀티코어로 다시 돌리면 몇 초면 끝난다.

### 3-1. 해시 꺼내기

```bash
ls ~/Library/Containers/com.kakao.KakaoTalkMac/Data/Library/Preferences/
# com.kakao.KakaoTalkMac.<대문자 HEX>.plist 를 찾는다

plutil -p "<위 plist 경로>" | grep -o 'DESIGNATEDFRIENDSREVISION:[0-9a-f]*'
```

보통 두 개가 나온다. 하나는 `sha512("0")`(빈 계정)이라 버린다 — 눈으로 대조하지 말고 `scripts/pick-account-hash.sh "<plist 경로>"`를 쓴다: 빈 계정을 제외해 정확히 1개가 남으면 그 해시를 출력하고 exit 0, 0개나 2개 이상이면 exit 2다. `kakaocli status`의 `Account hash:` 앞부분과 같아야 한다.

### 3-2. 원본 찾기

```bash
python3 scripts/recover-uid.py <sha512hex>
```

못 찾으면 범위를 늘린다(두 번째 인자, 기본 20억).

---

## 4. 키는 직접 유도한다

user ID를 알아도 끝이 아니다:

- `auth --user-id <ID>`는 되지만, **`chats` / `search` / `messages`는 `--user-id`를 안 받는다.** 자동탐지를 다시 돌려서 또 실패한다.
- `auth --verbose`의 `Secure key:`는 **`...`로 잘려서 출력된다.** 복사해 써도 `PRAGMA key failed`가 난다.

그래서 키를 직접 계산해 `--key`로 넘긴다. `KeyDerivation.swift`를 그대로 포팅한 스크립트가 있다.

```bash
UUID=$(kakaocli status | awk -F': *' '/Device UUID/{print $2}')
KEY=$(python3 scripts/derive-key.py "$UUID" <USER_ID>)

kakaocli chats   --key "$KEY" --limit 50
kakaocli search  "검색어" --key "$KEY" --limit 50 --json
kakaocli messages --chat-id <ID> --key "$KEY" --limit 3000 --json
```

**키와 토큰은 절대 출력하지 않는다.** 변수로만 넘긴다.

**위 `--key` 명령은 열쇠가 맞는지 처음 확인할 때만 쓴다. 평소 조회·감시는 §7의 `kakao_db.py`로 한다.** kakaocli는 열쇠를 `--key` 인자로만 받는다(환경변수·파일·stdin으로 받는 길이 없다 — `QueryCommand.swift`의 `@Option key`). 인자는 프로세스 명령줄이라 kakaocli가 도는 동안 `ps`·`pgrep -f`·`pgrep -fl`·활동 모니터에 열쇠 전문이 보이고, 그 출력을 본 에이전트의 세션 기록에 남는다(2026-11-25 몇 초마다 조회하는 감시의 `kakaocli query … --key`가 다른 에이전트의 `pgrep -fl KakaoTalk` 출력에 찍혔다). 프로세스를 찾을 땐 `pgrep -l`·`ps -o pid,comm`처럼 명령줄을 안 보는 꼴을 쓴다.

키는 난수가 아니라 **UUID + user ID에서 결정적으로 유도된다 — 매번 같은 값이고, 무효화 수단은 사실상 카카오톡 재설치(UUID 변경)뿐이다.** "일회용이니 찍혀도 된다"는 성립하지 않는다.

**`--key`를 안 받는 명령에 넘기지 마라 — usage 에러가 `error: unrecognized arguments: --key <키 전문>`처럼 키 전문을 그대로 출력한다.** 스크립트마다 인자가 다르다: `derive-key.py`는 위치 인자, `extract-photos.py`는 `--user-id`, kakaocli 하위명령은 `--key`. 확신 없으면 `-h`부터.

키가 화면에 찍혔으면 세션 로그도 오염된 것이다. 해당 에이전트의 세션 로그(`~/.claude/projects/<프로젝트>/<세션ID>.jsonl`, `~/.codex/sessions/...`, `~/.omo/agent/sessions/...`)에서 키 hex를 `sed -i '' -E 's/<키 앞 12자>[0-9a-f]+/[REDACTED-KEY]/g'`로 치환하고, 키 **중간 구간** 문자열로 재검색해 0건을 확인한다(앞자리만 검색하면 방금 친 명령어의 패턴 조각에 걸린다).

---

## 5. 조회할 때 알아둘 것

### 방 하나는 `kakao-room.py`로 한 번에 읽는다

```bash
export KAKAO_ENV_FILE=~/.config/<이름>/secrets.env
python3 scripts/kakao-room.py "<방 이름>" -n 30 --find <낱말> --find <낱말> --since 2026-11-01
```

방 번호·창 제목·인원·안 읽은 글, 최근 글, 그보다 앞선 글 가운데 낱말이 든 것, 보낼 때 쓸 인자까지 나온다. DB만 읽어 창이 열리지 않고 읽음 처리도 없다(약 0.2초). 이름은 띄어쓰기·기호와 뒤 숫자를 빼고 견준다(「홍길동」으로 「홍 길동86」도 찾는다). 그런 방이 여럿이면 똑같은 이름이 있어도 고르지 않고 마지막 글 날짜와 함께 후보만 낸다(`FAIL MANY_ROOMS`, 종료 코드 3 → `--chat-id`). 「이름이 비슷하고 더 최근인 방이 있다」가 나오면 옛 방을 집은 것일 수 있으니 다시 본다. 인증번호·비밀번호·토큰처럼 보이는 글은 가린다(`--raw`로 풀기) — 모양으로 고르는 것이라 다 가려지지는 않는다. 아래 SQL은 이 명령으로 안 되는 조회에 쓴다.

### 시각은 UTC다

JSON의 `timestamp`는 `YYYY-MM-DDTHH:MM:SSZ` 형식이다. **`Z`를 무시하고 그대로 읽으면 9시간 어긋난다.** KST로 바꿔서 보고한다.

```python
kst = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ") + timedelta(hours=9)
```

텍스트 출력(`--json` 없이)은 로컬 시각으로 보여주므로 둘을 섞어 쓰면 헷갈린다. **하나로 통일한다.**

### 보낸 사람 이름은 SQL로 붙인다

`messages` / `search`가 발신자를 `Unknown`으로 보여주는 건 조인을 안 해서일 뿐, **이름은 이미 DB에 있다.** `NTUser`에 오픈채팅 참여자까지 들어 있고 `NTChatMessage.authorId`로 그대로 걸린다.

```sql
SELECT datetime(m.sentAt,'unixepoch','+9 hours') AS kst,
       COALESCE(NULLIF(u.nickName,''), NULLIF(u.displayName,''),
                NULLIF(u.friendNickName,''), '(?)')            AS name,
       m.message
FROM NTChatMessage m
LEFT JOIN NTUser u ON u.userId = m.authorId
WHERE m.chatId = <CHAT_ID>
ORDER BY m.sentAt
```

`python3 scripts/kakao_db.py "<SQL>"`(§7, 열쇠를 명령줄에 싣지 않는다)로 돌린다. 결과는 값만 담긴 **2차원 배열 JSON**이라 컬럼명이 없다 — 순서로 받는다.

- `sentAt`은 unix epoch. `'+9 hours'`로 SQL 안에서 KST 변환이 끝난다(§ 시각 항목의 UTC 함정을 피할 수 있다).
- 오픈채팅 참여자는 방마다 닉네임이 다를 수 있다. `nickName`이 그 방 표시명이고, `displayName`/`friendNickName`은 내 주소록 기준이다. 위 `COALESCE` 순서가 실제 대화 표시에 가장 가깝다.
- 같은 사람이 여러 행으로 잡히기도 한다(`PRIMARY KEY (userId, linkId)`, `linkId`는 오픈링크별).

주요 테이블: `NTChatMessage`(chatId, logId, authorId, message, sentAt, attachment…), `NTUser`, `NTChatRoom`, `NTOpenLink`.

### 방 이름

`chats`가 방 이름을 `(unknown)`으로 보여줘도 DB로 충분하다. 오픈채팅 방 이름은 `NTOpenLink.linkName`에 있다(§6 「방 목록을 다시 뽑을 때」 SQL). 방을 특정할 땐 이름 대신 `chat_id`를 쓰고, `search`는 방 이름 없이 전 대화를 뒤진다.

### 조인은 메시지를 복제한다 — `logId`로 묶어라

`NTUser`의 기본키는 `(userId, linkId)`다. **오픈링크마다 행이 따로 생긴다.**
그래서 위 `LEFT JOIN`을 그대로 쓰면 **한 사람이 가진 행 수만큼 같은 메시지가 복제된다.**

```sql
SELECT datetime(m.sentAt,'unixepoch','+9 hours'),
       (SELECT COALESCE(NULLIF(u.nickName,''), NULLIF(u.displayName,''), '(?)')
          FROM NTUser u WHERE u.userId = m.authorId LIMIT 1) AS name,
       COALESCE(m.message,'')
FROM NTChatMessage m
WHERE m.chatId = <CHAT_ID> AND m.sentAt >= strftime('%s','<YYYY-MM-DD HH:MM:SS>')
GROUP BY m.logId          -- ← 이것 없이는 건수가 부풀려진다
ORDER BY m.sentAt
```

**조인 결과가 이상하면 발신자 수부터 세라.** `GROUP BY m.authorId`로 세면
같은 사람의 여러 닉네임이 한 `authorId`로 모여 바로 드러난다.

### 사진은 NTChatMessage에서 원본으로 되받는다

사진을 **로컬 파일 복호화로 꺼내려 하지 마라. 그건 막혀 있다.**
`NTChatMessage`의 **사진 메시지 `attachment`에 원본 풀해상도 서명 URL이 들어 있다.** 그걸 받는다.

막힌 경로:

- `fsCachedData/<UUID>` — 파일이 **암호화**돼 있다. JPEG/PNG/WebP 서명이 하나도 없다. 못 푼다.
- `Cache.db`의 CDN URL(`open.kakaocdn.net/dn`)로 받을 수는 있으나, **프로필 이미지가 같은 호스트를 써서** 사진과 프로필이 섞이고 방·발신자도 못 붙는다. **이 경로 쓰지 마라.**

되는 경로 — `NTChatMessage.attachment`는 **텍스트(type 1)만 `{}`이고, 사진 메시지엔 채워져 있다**:

- `type=2` (단일 사진) → `attachment.url` = 원본
- `type=27` (다중 사진) → `attachment.imageUrls[]` = 원본 여럿
- `type=3` (동영상) → `attachment.url`
- 각 행에 `chatId`·`authorId`·`sentAt`이 있어 **어느 방·누가·언제까지 정확히 붙는다.** 프로필과 안 섞인다.

```bash
# 방 전체 또는 KST 구간으로. 발신자 이름(NTUser 조인)·방ID·시각이 파일명/매니페스트에 붙는다.
python3 scripts/extract-photos.py --chat-id <CHAT_ID> --out kakao_photos
python3 scripts/extract-photos.py --since "<YYYY-MM-DD 00:00:00>" --until "<YYYY-MM-DD 23:59:59>"
# 먼저 목록·만료여부만: --list-only   /  동영상까지: --include-video
# ⚠️ 이 스크립트는 --key를 안 받는다. 키는 KAKAO_DB_KEY(§7)를 쓰고, 없으면 --user-id <USER_ID>(또는 KAKAO_USER_ID)로 내부에서 유도한다.
#    --key를 붙이면 usage 에러에 키 전문이 찍힌다(§4).
```

파일명 `{KST}_{발신자}_{logId}_{i}.jpg`, `manifest.csv`에 `kst,chatId,sender,logId,idx,http,file,url`을 기록한다.

**한계 — 서명 URL은 사진 전송 후 약 4일만 유효하다**(그 뒤 HTTP 410 Gone). 그보다 오래된 사진은 서명이 죽었고 로컬 캐시도 암호화라 **프로그램으로는 못 받는다**. 그때는 사용자 캡처로 넘긴다. 스크립트는 만료분을 410으로 표시하고 건너뛴다.

주의:
- **HEAD 요청은 이 CDN에서 거짓 404를 준다.** 반드시 GET(=`curl` 기본)으로 받는다.
- `authorId` → `NTUser` 조인은 §"조인은 메시지를 복제한다"의 `linkId` 함정과 무관하다(여기선 서브쿼리 `LIMIT 1`).
- 만료 여부는 `--list-only`로 먼저 본다(스크립트가 410을 표시한다).

### `messages`는 `text`가 없는 행을 섞어 준다

사진·입퇴장·시스템 메시지는 `text`가 `null`이다. `r.get('text') or ''`로 받는다. 안 그러면 `KeyError`로 죽는다.

`{"feedType":...}` 형태의 JSON 문자열이 그대로 본문에 들어있는 행도 있다. 시스템 이벤트다.

### 검색은 전 대화 대상이다

광고 메시지, 다른 방 대화까지 다 걸린다. 키워드 하나로 판단하지 말고 **날짜 분포를 먼저 세어** 관련 구간을 좁힌다.

### 큰 숫자는 문자열로 받는다

`chatId`·`logId`·`authorId`·`userId`는 2^53을 넘는 경우가 많다. `query` 결과 JSON을 JavaScript `JSON.parse`로 받으면 끝자리가 반올림되고(예: 가짜 값 `18400000000000001` → `18400000000000000`), 그 값으로 다시 조회하면 **오류 없이 0건**이 나와 「방이 비었다」로 오판한다. SQL에서 `CAST(chatId AS TEXT)`, `CAST(m.logId AS TEXT)`처럼 문자열로 받는다. 파이썬 `json`은 정수를 그대로 받으니 괜찮다.

### 보내는 중인 글은 임시 줄로 먼저 생긴다

카톡은 보내는 중인 글을 `logId = 9223372036854775807`(INT64 최대) 임시 줄로 먼저 쓰고, 다 보내면 진짜 `logId` 줄로 바꾼다. 몇 초 간격으로 DB를 읽는 감시가 그 사이에 걸리면 같은 글이 두 줄로 보인다. **「두 번 나갔다」고 판단하기 전에 임시 줄을 빼고 다시 센다.** 감시는 `WHERE m.logId <> 9223372036854775807`로 건너뛴다.

### 1:1 방·고친 글

- 상대와의 1:1 방은 `NTUser.directChatId`로 찾는다. 오픈채팅 프로필마다 `NTUser` 행이 따로 있어 같은 사람과 1:1 방이 여러 개일 수 있다.
- 본문이 `{"feedType":25,"hidden":true,"targetRevision":…}`인 줄은 가린 글이 아니라 **수정 기록**이다. 고치기 전 원문은 그 메시지 `extra`의 `modifyHistory.initMessage`에 있다.
- 카톡으로 보낸 파일은 받는 쪽에서 기한 안에만 받을 수 있다. 기한은 `attachment`의 `expire`로 본다.

### 조회 결과를 통째로 찍지 않는다

대화에는 남이 보낸 비밀번호·접속 토큰이 섞여 있을 수 있다. `message`를 통째로 화면에 찍으면 에이전트 세션 기록에 그대로 남는다. 흐름을 볼 때는 앞 몇십 자만 보거나 길이만 세고, 이미 찍혔으면 §4처럼 세션 기록에서 가린 뒤 그 값을 바꾼다(실제로 한 번 겪었다).

### 오픈채팅 답장은 스레드로 저장된다 — `threadId`부터 본다

오픈채팅에서 메시지에 「답장」하면 스레드로 열린다. DB에는 `type 26` + `attachment.src_logId`가 아니라 **`scope=3`, `threadId=<원글 logId>`**로 저장된다(`supplement`에 `{"scope":3,"threadId":…}`). 일반 메시지는 `scope=1`, `threadId=0`이다. 봇 등 일부 발신자는 `type 26` 방식도 쓰므로 둘 다 본다.

**누가 누구에게 한 말인지 순서로 짐작하지 마라.** 바로 위 메시지가 아니라 한참 전 글의 스레드 답장일 수 있다. 원글은 `threadId`로 찾는다:

```sql
SELECT datetime(m.sentAt,'unixepoch','+9 hours'), m.authorId, COALESCE(m.message,''),
       m.threadId, r.authorId AS rootAuthor, substr(COALESCE(r.message,''),1,40) AS rootHead
FROM NTChatMessage m
LEFT JOIN NTChatMessage r ON r.chatId = m.chatId AND r.logId = m.threadId
WHERE m.chatId = <CHAT_ID> AND m.scope = 3
GROUP BY m.logId
ORDER BY m.sentAt
```

감시 스크립트가 "내 글에 달린 답"을 잡으려면 `threadId`의 원글 작성자(`rootAuthor`)가 나인지도 본다.

---

## 6. 이 기기의 값은 `LOCAL.md`에 둔다

복구한 user ID, 자주 보는 방의 chatId, 방 운영 메모처럼 **그 기기·그 사람에게만 해당하는 값은 이 스킬 폴더의 `LOCAL.md`에 적는다.** `.gitignore`에 들어 있어 저장소에는 올라가지 않는다. 있으면 조회 전에 먼저 읽는다.

`LOCAL.md`에 둘 만한 것:

```
User ID       : <recover-uid.py로 찾은 값>
env 파일      : <§7의 secrets.env 경로>
자주 쓰는 방  : | 방 | linkId | chatId |
운영 메모     : 방별 공개하지 않는 기준·승인 절차
```

user ID는 계정이 바뀌지 않는 한 그대로다. 카카오톡을 재설치하거나 기기를 옮기면 UUID가 바뀌므로 키를 다시 유도한다.

방 목록을 다시 뽑을 때(이름은 `NTOpenLink`에 있다):

```sql
SELECT o.linkId, o.linkName,
       (SELECT c.chatId FROM NTChatRoom c WHERE c.linkId = o.linkId LIMIT 1)
FROM NTOpenLink o
```

---

## 7. 빠른 조회 — 열쇠·DB 경로를 env에 두고 `--db`를 넘겨라

한 기기에서 잰 값: 열쇠를 매번 만들면 `kakaocli status`가 15~60초 걸린다(User ID 자동탐지가 후보 4개를 다 돌고 실패한다). `kakaocli query`에 `--db`를 안 주면 DB 파일을 찾느라 `SELECT 1`도 약 11초다. **열쇠와 DB 경로를 미리 적어 두고 `--db`를 주면 둘 다 0.1초 안팎이다.**

### 7-1. env 파일 만들기 (한 번)

위치는 정해져 있지 않다 — 사용자가 고른다. 예: `~/.config/<이름>/secrets.env`, 권한 600.

**맥을 옮겼거나 카톡을 다시 설치했으면 이 파일을 새로 만든다.** 예전 맥의 DB도 함께 옮겨 오고 예전 열쇠로 여전히 열려서, 옛 값이 남아 있으면 오류 없이 멈춘 옛 글만 읽는다. `kakaocli status`의 `Database name:`도 그 옛 DB를 가리킨 적이 있다. 그래서 아래처럼 이 맥의 기기 UUID와 가장 최근에 쓰인 DB 파일로 만든다. `kakao_db.py`는 `KAKAO_USER_ID`가 있으면 이 맥 열쇠로 열리는 가장 최근 DB를 스스로 고르고, env 값이 다르면 `NOTE`를 stderr에 한 번 찍는다.

```bash
ENVF=~/.config/<이름>/secrets.env
mkdir -p "$(dirname "$ENVF")"; touch "$ENVF"; chmod 600 "$ENVF"
cp "$ENVF" "$ENVF.bak-$(date +%Y%m%d)"                      # 바꾸기 전 백업
sed -i '' '/^KAKAO_DB_KEY=/d;/^KAKAO_DB_PATH=/d;/^KAKAO_USER_ID=/d' "$ENVF"   # 예전 줄 지우기

UID_=<USER_ID>
UUID=$(ioreg -rd1 -c IOPlatformExpertDevice | awk -F'"' '/IOPlatformUUID/{print $4}')   # 이 맥의 기기 UUID
DIR="$HOME/Library/Containers/com.kakao.KakaoTalkMac/Data/Library/Application Support/com.kakao.KakaoTalkMac"
DBNAME=$(cd "$DIR" && ls -t | grep -E '^[0-9a-f]{78}$' | head -1)   # 가장 최근에 쓰인 DB
DB="$DIR/$DBNAME"
KEY=$(python3 scripts/derive-key.py "$UUID" "$UID_")
[ -f "$DB" ] && printf 'KAKAO_DB_KEY=%s\nKAKAO_DB_PATH="%s"\nKAKAO_USER_ID=%s\n' "$KEY" "$DB" "$UID_" >> "$ENVF"
unset KEY
awk -F= '/^KAKAO_DB_KEY=/{print "key length", length($2)}' "$ENVF"   # 256이면 맞다. 파일을 cat 하지 않는다
```

### 7-2. 쓰기

스크립트(`kakao_db.py`, `kakao-send.py`, `extract-photos.py`)는 값마다 **환경변수 → `KAKAO_ENV_FILE`이 가리키는 파일** 순서로 `KAKAO_DB_KEY`·`KAKAO_DB_PATH`·`KAKAO_USER_ID`를 찾는다. 열쇠가 없으면 예전처럼 `kakaocli status`로 만든다(느리다).

```bash
export KAKAO_ENV_FILE=~/.config/<이름>/secrets.env
python3 scripts/kakao_db.py "SELECT count(*) FROM NTChatMessage"   # 결과 JSON, 걸린 시간은 stderr
```

파이썬에서: `sys.path.insert(0, "<스킬>/scripts"); from kakao_db import derive_key, q` → `q(derive_key(), sql)`.

다른 DB(복제한 카톡 앱 등, §8-5)는 `query_db(<DB 경로>, <열쇠>, sql)`로 연다.

`kakao_db`는 kakaocli를 부르지 않는다. kakaocli `DatabaseReader.open`과 같은 순서(읽기 전용으로 열기 → `PRAGMA cipher_default_compatibility = 3`, 안 되면 4 → `PRAGMA KEY` → `sqlite_master` 확인)를 libsqlcipher(`brew install sqlcipher`, kakaocli가 링크하는 그 라이브러리 — 다른 곳이면 `KAKAO_SQLCIPHER_LIB`)로 이 프로세스 안에서 해서 열쇠가 명령줄에 실리지 않는다(§4). 결과도 `kakaocli query`와 같다 — 값만 담긴 2차원 배열, NULL·BLOB은 `""`(2026-11-25 두 DB에서 질의 6개씩 대조해 모두 같았다). 프로세스를 띄우지 않아 질의 하나가 0.01초 안팎이다.

**셸에서 `kakaocli query·search·messages·chats`를 `--key`와 함께 부르지 않는다.** 검색·방 목록·메시지도 §5의 SQL을 `kakao_db.py`로 돌린다.

- env 파일에는 열쇠 전문이 있다. 저장소·로그·화면에 내지 않는다(§4와 같다).
- 카카오톡 재설치·기기 변경·계정 변경으로 열쇠가 바뀌면 질의가 `PRAGMA key 실패`로 끝난다 → 7-1을 다시 한다.
- `KAKAO_DB_PATH`가 없거나 그 파일이 없으면 `kakaocli status`의 `Database name:`으로 찾는다(느리다).

---

## 8. 채팅 창으로 보내기(글·사진·파일·이모티콘·답장·멘션, 창 열기) — `scripts/kakao-send.py`

사용자의 마우스·키보드를 쓰지 않고(System Events 접근성만) 채팅 창으로 글·사진·파일·답장·멘션을 보낸 뒤, DB에 내 메시지가 생겼는지로 성공을 판정한다. 카톡을 앞으로 띄우지 않는다 — 사용자가 보던 창은 맨 위 그대로다. 창이 닫혀 있으면 `--open`으로 본창 목록에서 연다(§8-2, 나와의 채팅 기준 보내기까지 약 6초). 사진·파일은 「파일전송」 단추로 뒤에서 보낸다(§8-1). 이모티콘은 §8-6(Aside Computer Use 필요), 답장은 §8-3, 멘션은 §8-4, 복제한 카톡 앱 같은 다른 대상 앱은 §8-5.

```bash
export KAKAO_ENV_FILE=~/.config/<이름>/secrets.env
python3 scripts/kakao-send.py --window "<창 제목>" --chat-id <CHAT_ID> --file msg.txt              # 미리보기만(기본, 카톡 안 건드림)
python3 scripts/kakao-send.py --window "<창 제목>" --chat-id <CHAT_ID> --file msg.txt --dry-run    # 넣었다 지우기만
python3 scripts/kakao-send.py --window "<창 제목>" --chat-id <CHAT_ID> --file msg.txt --me <USER_ID> --send
# 권장(한 번에): 인원·같은 글·창·방 확인 → 보내기 → 기록 대조. 확인만 하려면 --send 대신 --check
python3 scripts/kakao-send.py --window "<창 제목>" --chat-id <CHAT_ID> --expect-members <인원> --open --file msg.txt --send
# 사진·파일: --photo / --attach (여러 번 쓸 수 있다, --file과 섞어도 된다 — 적은 순서대로 보낸다, 이어진 사진 2장 이상은 「사진 N장」 묶음 하나)
python3 scripts/kakao-send.py --window "<창 제목>" --chat-id <CHAT_ID> --photo a.jpg --attach report.pdf --dry-run
python3 scripts/kakao-send.py --window "<창 제목>" --chat-id <CHAT_ID> --photo a.jpg --attach report.pdf --me <USER_ID> --send
# 사진 여러 장을 「사진 N장」 묶음 하나로: --photo를 여러 번(열기 시트에서 함께 고른다 — 카톡이 앞으로 안 온다)
python3 scripts/kakao-send.py --window "<창 제목>" --chat-id <CHAT_ID> --photo 1.jpg --photo 2.jpg --me <USER_ID> --send
# 「파일전송」 길이 안 될 때만 --paste (클립보드 붙여넣기 — 카톡이 몇 초 앞으로 온다)
# 카카오 이모티콘(§8-6): DB attachment의 path 그대로
python3 scripts/kakao-send.py --window "<창 제목>" --chat-id <CHAT_ID> --emoticon 2222021.emot_003.png --me <USER_ID> --send
# 닫힌 창 열기(§8-2): 열기만, 또는 보내기 전에 닫혀 있으면 열기
python3 scripts/kakao-send.py --window "<창 제목>" --open-only
python3 scripts/kakao-send.py --window "<창 제목>" --chat-id <CHAT_ID> --file msg.txt --open --me <USER_ID> --send
# 답장(§8-3)·멘션(§8-4): --file 하나와만
python3 scripts/kakao-send.py --window "<창 제목>" --chat-id <CHAT_ID> --file reply.txt --reply-to <원글 logId> --me <USER_ID> --send
python3 scripts/kakao-send.py --window "<창 제목>" --chat-id <CHAT_ID> --file msg.txt --mention "<그 방에 보이는 이름>" --me <USER_ID> --dry-run
```

`--file`은 **보낼 글이 든 텍스트 파일**이다. 파일 자체를 보내려면 `--attach`를 쓴다.

| 끝 줄 | 뜻 |
|---|---|
| `PREVIEW_ONLY` | `--send`도 `--dry-run`도 없어서 보낼 곳·글·파일만 찍었다(종료 코드 2). 카톡을 건드리지 않았다 |
| `DRYRUN_OK` | 글은 넣은 값이 파일과 같았고 다시 비웠다. 사진·파일은 붙여 넣어 확인 시트 「N개 전송」까지 갔다가 취소했다. 보내지 않았다 |
| `SENT_OK <KST>` | 모두 DB에서 내 메시지로 찾았다. 항목마다 `TEXT_OK`·`PHOTO_OK type=2 …`(여러 장 묶음은 type=27)·`ATTACH_OK type=18 …`·`MENTION_OK …` 줄이 앞에 나온다. 글은 `CONTENT SAME`(DB 글 전체 = 파일) 줄도 나온다 |
| `SENT_OK … REPLY_FALLBACK=<이유>` | `--reply-fallback`: 답장을 못 붙여(이유 = 그 단계 이름) 입력칸 0자·내 새 글 0개를 확인한 뒤 같은 글을 **답장을 빼고** 보냈다(§8-3) |
| `REPLY_OK logId=… to=…` | 답장이 DB에서 원글에 이어졌다(`REPLY_LINK src_logId`=type 26, `REPLY_LINK threadId`=오픈채팅 scope 3, `threadId(root)`=스레드 댓글에 단 댓글이 스레드 뿌리로 들어감) |
| `FAIL CONTENT_MISMATCH` | 글은 나갔는데 DB 글이 보낸 파일과 다르다. 다시 보내지 마라 — 그 방을 DB로 확인한다 |
| `FAIL ROOM_MISMATCH` | 창에 보이는 최근 글이 `--chat-id` 방 DB의 최근 글과 맞지 않아 **보내기 전에** 멈췄다(같은 이름의 다른 방 창일 수 있다). 보내지지 않았다 |
| `FAIL AMBIGUOUS_WINDOWS` | 같은 이름의 채팅 창이 둘 이상이라 보내지 않았다 |
| `FAIL TOO_LONG` | 글이 3,999자를 넘는다. 카톡이 뒤를 자르므로 나눠서 보낸다. 카톡을 건드리지 않았다 |
| `FAIL WRONG_ROOM chat=…` | 창 이름이 `--chat-id` 방이 아니었다 — 글이 다른 방(chat=…)으로 나갔다. 다시 보내지 마라 |
| `OPEN_OK <제목> OPENED·ALREADY_OPEN` | `--open-only`로 창을 열었거나 이미 열려 있었다. 아무것도 보내지 않았다 |
| `BEFORE_OK members=… same_text=0` | 보내기 직전 DB 확인을 통과했다(인원, 24시간 안의 같은 글) |
| `ONE_COPY` | 이번에 나간 같은 글이 모든 방을 통틀어 이 방의 한 건뿐이다 |
| `FAIL MEMBER_COUNT_DIFFERS` | `--expect-members`와 DB 인원이 다르다. 보내지 않았다 |
| `FAIL ALREADY_SENT <시각> logId=…` | 24시간 안에 이 방에 보낸 같은 글(또는 앞 40자가 같은 긴 글)이 있다. 보내지 않았다. 일부러 또 보낼 때만 `--allow-duplicate` |
| `FAIL SENT_MORE_THAN_ONCE chat=… logId=…` | 글은 나갔고, 같은 글이 한 건 더 있다. 다시 보내지 말고 적힌 방을 본다 |
| `CHECK_OK` | `--check` 통과. 입력도 전송도 하지 않았다 |
| `FAIL LEAKED <logId>` | 답장·멘션 dry-run이나 실패 뒤 DB에 내 새 글이 생겼다 — 보내면 안 되는 글이 나갔다. 그 방을 바로 확인한다 |
| `FAIL REPLY_NOT_LINKED` | 글은 나갔지만 답장으로 이어지지 않고 보통 글로 갔다. 다시 보내지 마라 |
| `FAIL WINDOW_OPEN_FAILED <이유>`·`AMBIGUOUS` | `--open`으로 창을 못 열었다. 이유가 `NEAR_MISS`면 DB로 짐작한 줄 근처에 그 방이 없었다 — 열쇠(`KAKAO_ENV_FILE`)가 env에 있는지 보고, 그래도면 `--full-scan`(느리다). 같은 이름 줄이 여럿이면 `--open-hint`(§8-2). 이유가 `ROOM_IN_FOLDER`면 「조용한 채팅방」·오픈프로필 묶음 안의 방이라 본창 목록에 줄이 없다 — 그 방 창을 사람이 열어 둬야 한다 |
| `EMOTICON_OK type=… logId=… <path>` | 이모티콘이 나갔고 DB의 path가 요청과 같다(§8-6) |
| `FAIL EMOTICON_ITEM_NOT_OWNED`·`EMOTICON_NOT_IN_GRID`·`EMOTICON_CELL_NOT_PRESSED` | 그 상품이 이 맥 이모티콘 창에 없거나, 그 순번 칸이 격자에 없거나, 칸을 누르지 못했다. 보내지 않았다 |
| `FAIL EMOTICON_MISMATCH` | 다른 이모티콘이 나갔다. 다시 보내지 마라 — 그 방을 DB로 확인한다 |
| `FAIL ASIDE_…` | Aside가 없거나 Computer Use가 꺼져 있거나 응답이 없다(§8-6). 보내지 않았다 |
| `FAIL NO_OPEN_PANEL`·`FILE_NOT_IN_LIST`·`AMBIGUOUS_FILE`·`NO_FILE_VIEW` | 「파일전송」 열기 시트에서 멈췄다(§8-1). 보내지 않았다. `NO_FILE_VIEW`는 열기 시트가 아이콘·갤러리 보기일 때다 — 계층 보기나 목록 보기로 바꾸거나 `--paste` |
| `FAIL USER_BUSY` | 최대 대기(`KAKAO_MAX_WAIT`, 기본 60초) 동안 사용자가 키보드·마우스에서 손을 떼지 않았다(§8-1). 카톡을 건드리지 않았고 보내지 않았다 |
| `FAIL USER_INPUT` | 선택 창·확인 시트가 떠 있는 동안 사용자 입력이 와서 취소하고 멈췄다. 보내지 않았다. 사용자의 Return으로 나갔을 수도 있으면(`mayHaveSent`) 스크립트가 DB를 먼저 보고 `PHOTO_OK`나 `NOT_IN_DB`로 끝낸다 |
| `FAIL PANEL_CLOSED` | 우리가 닫지 않았는데 열기 시트가 없어졌다. 보내지 않았다 |
| `FAIL FILE_DISABLED` | 열기 시트에서 그 파일이 비활성이라 고를 수 없었고, 한 번 닫았다 다시 열어도 같았다(§8-1). 보내지 않았다 |
| `FAIL MENTION_NOT_FOUND`·`MENTION_AMBIGUOUS`·`PICKER_NOT_SHOWN`·`WINDOW_NOT_MAIN` | 멘션 칩을 못 만들어 입력칸을 비우고 멈췄다(§8-4) |
| `FAIL WRONG_APP`·`APP_COUNT` | `--pid`의 앱 번들 ID가 `--bundle-id`와 다르거나, 그 번들 ID 앱이 여럿 떠 있다(§8-5) |
| `FAIL STAGE_CONFLICT` | `~/Downloads`에 같은 이름의 다른 파일이 있다. 덮지 않는다 — 파일 이름을 바꿔서 다시 |
| `FAIL TYPE_MISMATCH` | 보내졌지만 기대한 종류가 아니다(예: `--photo`에 사진이 아닌 파일을 줘서 type 18로 갔다). 다시 보내지 마라 |
| `FAIL NO_PASTE_MENU`·`NO_CONFIRM_SHEET`·`COUNT_MISMATCH` | 붙여넣기 메뉴·확인 시트 단계에서 멈췄거나 시트의 개수가 달랐다(취소함). 보내지 않았다 |
| `FAIL WINDOW_NOT_OPEN` | 그 제목의 창이 없다 — `--open`을 주면 본창 목록에서 한 번 연다 |
| `FAIL BOX_NOT_EMPTY` | 입력칸에 이미 글이 있다. 덮지도 지우지도 않는다 |
| `FAIL VALUE_MISMATCH` | 넣은 값이 (0.5초 간격 4번 다시 읽어도) 파일과 달라 입력칸을 비우고 멈췄다. 출력 `boxLen`이 비운 뒤 남은 글자 수다 |
| `FAIL NOT_IN_DB` | 버튼은 눌렀는데 15초 안에 DB에 안 보인다(다른 방에서도 안 보인다) |

- `kakao-send-ui.js`(JXA)는 창의 scrollArea 안 `textArea`(description `메시지 입력`)와 `button 전송`만 바로 짚는다(약 0.2초). **창 전체 접근성 트리를 훑지 마라** — 창 전체를 읽으면 25~30초, System Events로 목록 행을 훑으면 150초가 넘는다.
- 카카오톡은 `AXPress`에 오류를 돌려줘도 실제로 보낸다. 그래서 성공은 DB(내 `authorId`, 누른 시각 이후, 앞 40자 일치)로만 판단한다. UI 단계가 `VALUE_MISMATCH`·`AX_ERROR`·`UI_TIMEOUT` 등으로 실패해도 입력칸에 남은 우리 글을 비우고 DB를 6초 더 본다. `NOT_IN_DB`가 나오면 **다시 보내기 전에 DB로 그 방을 먼저 확인한다**(중복 전송 방지).
- **`SENT_OK`·`REPLY_OK`는 나갔다는 것만 보여 준다.** 그래서 보낸 뒤 DB에 남은 글 전체를 파일과 글자 대조해 `CONTENT SAME`을 찍는다(멘션 글은 끝이 파일 글과 같은지). 단 파일 자체가 낡은 글이면 낡은 글이 SAME으로 나간다 — 앞서 보낸 글을 고쳐 다시 보낼 때 옛 변수·옛 파일을 그대로 써서 같은 글이 두 번 나간 일이 있다. 보낼 글은 보내기 직전에 새 파일로 쓰고, 미리보기(`PREVIEW 글`)로 내용을 확인한 뒤 `--send`.
- **창이 정말 `--chat-id` 방인지 보내기 전에 맞춰 본다**(2026-12-22). 창 제목은 방 이름뿐이라 같은 이름의 다른 방을 못 가린다. 그래서 그 방 DB의 최근 글(글자 글 최대 8개)이 창 마지막 40줄에 절반 넘게 보이는지 보고, 아니면 `ROOM_MISMATCH`로 멈춘다. 맞춘 수는 출력 `room`(예: `8/8`)에 나온다. 열쇠가 env에 없거나 그 방 최근 글에 글자 글이 없으면 맞춰 보지 못하고 `room: none`으로 보낸다. 그렇게 보낸 글이 다른 방으로 갔을 때는 `--chat-id` 방에서 안 보인 뒤 내 새 글을 다른 방에서 찾아 `FAIL WRONG_ROOM chat=<실제 방>`으로 알린다.
- 창 제목은 방 이름 그대로다(나와의 채팅은 내 이름 — DB에서는 `NTChatRoom.type=5`인 방). 닫힌 창은 `--open`·`--open-only`로 연다(§8-2). 카카오톡을 재시작하면 열린 채팅 창이 모두 닫힌다.
- **보내는 UI 동작은 한 번에 하나만.** 같은 앱에 두 프로그램이 동시에 보내면 입력칸·클립보드·주 창이 섞인다. 여러 프로세스가 보낸다면 파일 잠금(flock) 하나로 줄 세운다.
- **기본은 미리보기다** — 실제 전송은 `--send`가 있을 때만(남에게 닿는 스크립트는 기본이 미리보기). 처음 쓰는 방·창이면 `--dry-run`부터. 실제 전송은 사용자가 시킨 글만 한다.
- 권한: 손쉬운 사용(osascript를 부르는 앱), 전체 디스크 접근(DB 확인).
- `메시지 입력`·`전송`은 한국어 UI에서 확인한 이름이다. 다른 언어 UI면 `kakao-send-ui.js`의 두 문자열을 바꾼다.
- JXA 메모: `app.read(path, {as:'utf8'})`는 null을 준다 → `$.NSString.stringWithContentsOfFileEncodingError`로 읽는다.

### 8-1. 사진·파일은 「파일전송」 단추로 뒤에서 보낸다 — `kakao-attach-ui.js`(묶음도 여기서 함께 고르기, 또는 `--paste`의 `kakao-clip-ui.js`)

- **기본 길(뒤에서)**: 채팅 창의 「파일전송 ⌘O」 AXPress → 열기 시트 → 사이드바 「다운로드」 선택 → 그 이름의 파일을 골라 「열기」(계층 보기는 그 열 목록의 `AXSelectedChildren`, 목록 보기는 목록의 `AXSelectedRows`를 AX C API로 바꿔 고른다) → 확인 시트 「N개 전송」. 마우스·키보드·클립보드를 쓰지 않고 카톡을 앞으로 띄우지 않는다. 시트는 채팅 창에 붙어 뜨고 사용자가 보던 창 아래에 머문다(2026-11-18 나와의 채팅에 사진 1장: 6.2초, DB type 2, 맨 앞 앱·창 그대로).
- **사진 여러 장 묶음도 이 길로 된다**: `kakao-attach-ui.js <창> send a.png b.png …`처럼 이름을 여러 개 주면 열기 시트에서 한 번에 함께 골라(계층 보기는 그 열 목록 `AXSelectedChildren`에, 목록 보기는 `AXSelectedRows`에 배열을 AX C API로 넣는다) 「N개 전송」을 누른다. 카톡이 「사진 N장」 묶음 하나(type 27)로 보낸다 — 2026-11-24 복제본 카톡의 나와의 채팅에 2장·4장(계층 보기, 닫힌 창을 연 뒤 포함) 모두 type 27, 맨 앞 앱·맨 위 창 그대로, 클립보드 안 씀. 「묶어보내기」 안내 시트가 뜨면 「확인」을 누른다(아직 한 번도 안 떴다). 목록 보기도 된다: 2026-11-24 복제본 카톡 나와의 채팅에 2장 두 번 type 27, 1장 type 2, 맨 앞 앱·맨 위 창 그대로(예전엔 System Events로 `AXSelectedRows`를 넣어 무시됐다 — 2026-10-18).
- **함정 — 목록 보기 줄을 System Events로 읽으면 줄마다 약 0.5초다.** 다운로드에 392개가 있을 때 20줄에 9.99초라 한 번 훑는 데 3분이 넘어 120초 제한에 끊겼다(2026-11-24). 그래서 목록 보기 줄 이름은 AX C API로 읽는다(392줄 1.3초).
- `kakao-send.py`도 이어진 `--photo` 2장 이상을 이 길로 한 번에 넘겨 묶음 하나로 보낸다(2026-11-24 카톡 앱 나와의 채팅 2장: 계층 보기·목록 보기 각 한 번 type 27). 파일(`--attach`)은 하나씩 보낸다(앞 것이 DB에 들어온 뒤 다음 것).
- **함정 — 계층 보기 항목의 `AXOpen`(더블클릭)은 먹다 말다 한다.** 2026-11-23 mp4 한 파일로 같은 `AXOpen`이 18번 중 4번만 확인 시트를 띄웠다 — 3번 연달아 된 바로 뒤 10번 연달아 아무 일도 안 했다(열기 시트가 그대로 남아 `NO_CONFIRM_SHEET`, 시작 폴더가 「다운로드」든 다른 폴더든, 맨 앞 앱·`restoreFront`와도 상관없었다). System Events로는 항목을 고를 수도 없다(항목에 `AXSelected`가 없고, 목록의 `AXSelectedChildren`에 넣으면 「유형을 변경할 수 없습니다」). 그래서 `kakao-attach-ui.js`는 JXA의 AX C API(`AXUIElementSetAttributeValue`)로 그 열 목록의 `AXSelectedChildren`을 그 항목으로 바꾼 뒤(돌려주는 값은 -25205여도 실제로 골라진다) 「열기」가 켜지면 누른다 — 고친 뒤 dry-run 2번·전송 1번 모두 확인 시트까지 갔다(7~8초).
- `--attach`로 보낸 mp4는 동영상(type 3)이 아니라 파일(type 18)로 들어간다(2026-11-23 실측, 크기는 원본과 같음).
- 열기 시트는 마지막에 쓴 폴더·보기 방식으로 열린다. 계층 보기와 목록 보기를 다루고, 아이콘·갤러리 보기면 보기 방식을 바꾸지 않고 `NO_FILE_VIEW`로 멈춘다. 경로 입력(⇧⌘G)은 카톡 PID로 키를 보내도 먹지 않았다 — 그래서 파일은 `~/Downloads` 바로 아래에 있어야 한다(아래 복사 규칙). 이 길을 쓰면 열기 시트가 기억하는 폴더가 「다운로드」로 바뀐다.
- **열기 시트 보기 방식은 앱별이 아니라 맥 전체 설정이다**(`defaults -g`의 `NSNavPanelFileListModeForOpenMode2`·`NSNavPanelFileLastListModeForOpenModeKey`). 한 앱에서 바꾸면 다른 앱 열기 창도 그 보기로 열린다 — 2026-11-24 복제본 카톡에서 목록 보기로 바꾼 동안 카톡 앱 열기 시트도 목록 보기로 열렸다. 스크립트는 보기를 바꾸지 않는다. 시험으로 바꿔야 하면 시트의 `AXMenuButton`(도움말 「아이콘, 목록 또는 계층으로 보고…」, 설명이 지금 보기 이름) AXPress → 그 아래 `AXMenu`의 「아이콘」·「목록」·「열」(계층 보기) AXPress, 끝나면 원래 보기로 되돌린다.
- 「파일전송」을 직접 누르는 새 스크립트는 시트가 뜬 뒤 `restoreFront`(`kakao-attach-ui.js`)를 꼭 부른다. 안 부르면 열기 시트·채팅 창이 사용자가 보던 창 위로 올라와 머문다(2026-11-24 보기 바꾸기 탐색 스크립트: 열기 시트 40초·채팅 창 11초가 사용자의 Discord 창보다 위, 앱은 앞으로 안 옴).
- **`--paste` 길(클립보드 붙여넣기, `kakao-clip-ui.js`)**: 「파일전송」 길이 안 될 때(예: 열기 시트가 아이콘·갤러리 보기라 `NO_FILE_VIEW`) 쓴다. 사진 여러 장은 여기서도 묶음 하나(type 27)다. 카톡이 몇 초 앞으로 온다.
- `--paste` 순서: 클립보드를 통째로 저장 → NSPasteboard에 파일 URL·`NSFilenamesPboardType` → 카톡을 잠깐 앞으로, 그 창 AXRaise, 입력칸(`메시지 입력`) 초점 → 메뉴 「편집 → 붙여넣기」 AXPress → 확인 시트 「N개 전송」 → (사진 여러 장이면 「묶어보내기」 안내 시트 「확인」) → 쓰던 앱을 다시 앞으로 → 클립보드 되돌림. 성공은 DB의 새 행 type으로만 판정한다(사진 2, 파일 18, 여러 장 묶음 27).
- **카톡이 맨 앞 앱일 때만** 붙여넣기가 먹는다(뒤에 있으면 아무 일도 안 한다 — 창 AXRaise·AXMain·AXFocused로도, ⌘V를 카톡 PID에만 보내도 안 됨, 2026-11-18 다시 확인). 그래서 몇 초 앞으로 띄우고, 끝나면 원래 맨 앞 앱(PID로 비교)과 원래 클립보드(모든 항목·종류)를 되돌린다. 출력 JSON의 `clipRestored`·`clipTextSame`으로 확인한다.
- 두 길 모두 `~/Downloads` 아래 파일만 쓴다(붙여넣기는 외장 디스크 경로를 「존재하지 않는 항목」으로 본다). 그래서 `kakao-send.py`가 다른 곳의 파일을 **같은 이름으로 `~/Downloads`에 잠깐 복사**하고 끝나면 지운다. 이름을 바꾸지 않는 것은 받는 사람에게 파일 이름이 그대로 보이기 때문이다. `NOT_IN_DB`면 복사본을 남겨 두고 경로를 알려 준다.
- **함정 — 열기 시트에 떴던 이름의 파일을 지웠다가 같은 이름으로 다시 만들면, 다음 시트에서 그 파일만 비활성이다(2026-12-22 실측, 목록 보기).** 계층 보기에서는 재현되지 않았다(시험 횟수는 적다). 같은 사진으로 다시 시도하면 `~/Downloads` 복사본이 바로 이 경우라 `NOT_ALL_SELECTED`로 계속 막혔다. PNG·JPG, `com.apple.quarantine`, 카톡 앞·뒤, Spotlight 색인과 상관없고, 30초를 기다리거나 시트를 연 채 15초를 둬도 풀리지 않는다. 시트를 닫고 다시 열면 풀린다. 그래서 `kakao-attach-ui.js`는 고르지 못하면 「열기」를 누르기 전에 닫고 한 번만 다시 연다(출력 `reopened`). `--paste`는 이 영향을 받지 않는다.
- **기본과 예비.** 기본은 「파일전송」 길이다(카톡을 앞으로 안 띄우고 클립보드를 안 쓴다). `FILE_DISABLED`·`NOT_ALL_SELECTED`·`NO_FILE_VIEW`·`FILE_NOT_IN_LIST`·`NO_OPEN_PANEL`처럼 보내기 전에 멈춘 때만 `--paste`로 한 번 더 한다. `NOT_IN_DB`나 불분명한 결과 뒤에는 쓰지 않고 DB부터 본다. `--attach` 여러 개를 하나씩 보내다 멈추면 끝 줄이 `…_AFTER_<이미 보낸 개수>`다 — 남은 것만 보낸다.
- **사용자 조작과 겹쳐도 실패한다(2026-12-22 시스템 로그).** 사용자가 치던 키가 열기 시트로 들어간 0.02초 뒤 시트가 닫히고 `NO_FILE_VIEW`가 났다. `--paste` 때는 치던 글쇠가 카톡으로 들어가고 `NO_CONFIRM_SHEET`가 났다.
- 그래서 두 길 모두 시작 전에 손을 뗄 때까지 기다린다: 입력이 `KAKAO_QUIET_SEC`(기본 3초) 동안 없어야 하고 카톡이 맨 앞이면 3배다. `KAKAO_MAX_WAIT`(기본 60초)를 넘으면 `USER_BUSY`. 시작한 뒤에는 키 누름·클릭·스크롤이 오면 취소하고 `USER_INPUT`(마우스 움직임만으로는 멈추지 않는다). 키 내용은 읽지 않는다. 자동으로 다시 보내지 않는다. 글·답장·멘션·창 열기에는 아직 없다.
- `--paste`에서는 같은 종류(`--photo`끼리, `--attach`끼리)가 이어지면 한 번에 붙인다. 기본 길은 이어진 `--photo`만 한 번에 고르고 `--attach`는 하나씩 보낸다.
- `파일전송`·`다운로드`·`열기`·`편집`·`붙여넣기`(또는 `Paste`)·`메시지 입력`·`취소`·`N개 전송`·`확인`은 한국어 UI에서 확인한 이름이다.

### 8-2. 닫힌 창 열기 — `kakao-open-ui.js` (`--open`, `--open-only`)

- 순서: 본창이 채팅 탭이 아니면 메뉴 「창 → 채팅」 AXPress → DB로 짐작한 줄 근처에서 **이름과 인원이 모두 맞는 줄**을 찾는다 → **그 줄을 선택하고 Return을 카톡 PID에만 보낸다**(목록에서 한 번 클릭 → Return과 같은 길) → 그 제목의 창이 생겼는지 확인 → 목록을 바꿨으면 처음 쪽으로 되돌린다. 마우스·클립보드를 쓰지 않고 카톡을 앞으로 띄우지 않는다.
- **줄 이름 앞의 방 종류는 떼고 비교한다.** 카톡 26.10.0부터 첫 글자칸이 「오픈채팅, <방 이름>」·「나와의 채팅, <내 이름>」·「팀채팅, <방 이름>」으로 나온다(창 제목에는 없다). 화면에서 확인한 이 세 말만 뗀다. 모르는 말이 붙어 있으면 이름 없는 단체방(「가람, 나래」)일 수도 있어 열지 않고 `UNKNOWN_ROW_KIND`와 후보 줄(`candidates`: 번호·이름·인원)을 낸다.
- **인원도 맞춘다.** 이름 다음 글자칸의 「175명」을 DB `activeMembersCount`와 비교한다(2026-12-23 인원이 나온 57줄 모두 일치). 이름은 같은데 인원이 다르면 `MEMBER_COUNT_DIFFERS`와 후보 줄을 낸다. 같은 이름 방이 여럿일 때 이것으로 갈린다.
- **System Events를 쓰지 않는다**(목록 분리 단추와 오픈프로필 via 길만 예외). 2026-12-23 2,610줄 목록에서 System Events가 4분 넘게 막혀 창을 못 열었다. 지금은 카톡에 직접 거는 요청마다 3초, 전체 30초(`--full-scan`은 230초) 제한이 있고, 넘으면 `TIMEOUT`과 멈춘 단계(`phase`)를 낸다. 카톡이 맨 앞이면 손을 뗄 때까지 기다린다(`USER_BUSY`).
- 실측(2026-12-23, 2,610줄): 팀채팅·이름 있는 단체방·이름 없는 단체방·오픈채팅 13곳(5번째~2,323번째 줄)을 1.0~1.6초에 열었다.
- **줄 찾기는 목록을 다 읽지 않는다.** 느린 것은 카톡이 화면 밖 줄 내용을 내주는 쪽이다(줄 하나에 약 0.07초, 2,610줄이면 약 3분). 그래서 `kakao-send.py`가 DB로 그 방의 줄 번호를 짐작해 6번째 인자 `near`로 넘기고, 스크립트는 그 근처(위아래 20줄까지)만 한 줄씩 읽는다. **근처에 없으면 다 읽지 않고 `NEAR_MISS`로 바로 멈춘다.** 목록을 다 읽게 하려면 `kakao-send.py --full-scan`(7번째 인자 `full`) — 기본 절차가 아니다. 본창 목록 순서(2026-11-18 앱 목록과 DB 대조): 묶음 줄(조용한 채팅방 type 10000, 댓글 모아보기 10001) → 상단 고정 방(`pin` 0 이상, 큰 값 먼저) → 나머지는 `NTChatRoom.lastUpdatedAt` 내림차순, 「안 읽은 방 먼저」 정렬이면 안 읽은 글이 있는 방이 그 안에서 먼저. 이 정렬 설정 값은 DB 설정 표(`NTSetting`)에 없어서 두 경우의 줄 번호를 둘 다 넘긴다(출력 `near.guess`). `vtype = 1`인 방은 본창 목록에 없다 — 조용한 채팅방이나 오픈프로필 묶음(type 9999, linkId가 같은 type 3 방들) 안에 들어 있어, `kakao-send.py --open`은 `ROOM_IN_FOLDER`로 바로 멈춘다.
- **보던 창은 맨 위 그대로 둔다.** 끝나는 순간 화면 맨 위 창이 카톡 것이면, 그 순간 맨 앞 앱의 초점 창을 `AXRaise`로 다시 맨 위에 올린다(출력 `frontRaised`, 카톡이 맨 앞 앱이면 하지 않는다). 시작할 때 창을 잡아 두면 그사이 앱을 바꾼 경우 낡은 창이 올라가므로(2026-11-18 실측) 끝나는 순간의 상태로만 판단한다. Return은 선택된 줄이 그 방 하나이고 초점이 본창 목록에 있을 때만 보낸다 — PID로 보낸 키는 그 앱의 초점 요소로 가서, 채팅 창 입력칸에 들어가면 치던 글이 보내질 수 있다. 확인이 안 되면 키를 보내지 않고 멈춘다(`SELECT_NOT_CONFIRMED`·`FOCUS_NOT_CONFIRMED`·`SELECT_CHANGED`). 예전의 우클릭 메뉴 길은 본창을 보던 창 위로 올리고 System Events로 스크롤까지 해야 해서 뺐다(오픈프로필 via 길에만 남음).
- **카톡 설정 「오픈채팅 목록 분리」(설정 > 채팅 > 채팅방 관리)에 따라 본창 목록 모양이 다르다.** 값은 DB `NTSetting`의 `openchatlist_issperated`(카톡 철자 그대로, `boolValue` 1=분리) — 2026-11-18 설정을 끄자 이 값이 0이 되고 `updatedRefAt`이 누른 시각으로 바뀌었다. 앱 plist에는 없다. 꺼져 있으면 채팅 탭에 「오픈채팅」 단추가 없고 한 목록에 다 있다(실측 704줄 = 채팅 655 + 오픈채팅 49) — 바꿀 것이 없다(출력 `listSide: "none"`). **설정을 바꾼 적이 없는 맥에는 이 값이 아예 없고, 한 목록이다**(2026-12-23). 예전 판은 값이 없으면 나뉜 것으로 세어, 오픈채팅방은 모두 못 찾고 다른 방도 아래로 갈수록 번호가 밀렸다(2,000번째 줄에서 23줄).
- **분리가 켜져 있으면 「채팅」·「오픈채팅」 두 쪽 중 한쪽만 보인다.** 「창 → 채팅」은 채팅 탭으로만 옮기고 지금 보이는 쪽은 그대로 두어, 오픈채팅 쪽(한 기기 49줄)일 때는 1:1·일반방·나와의 채팅 줄이 없다(예전 판은 여기서 `NOT_IN_LIST`로 멈췄다). 그래서 그 방 쪽부터 찾고, 없으면 본창의 `AXButton 채팅`·`AXButton 오픈채팅` 중 다른 쪽을 AXPress해 다시 찾는다. 그 방 쪽은 `kakao-send.py`가 `--chat-id`의 `NTChatRoom.linkId`(0보다 크면 오픈채팅)로 정해 5번째 인자 `side`로 넘긴다(env에 열쇠가 있을 때만, 없으면 지금 쪽부터).
- 눌렀는데 그 제목 창 대신 다른 창이 생기면 `OPENED_OTHER_WINDOW`와 그 창 이름(`other`)을 낸다 — 2026-11-18 704줄 목록 시험에서 나와의 채팅을 열려다 다른 오픈채팅 창이 뜨고 그 제목 창은 안 열린 일이 한 번 있었다(같은 때 다른 프로그램도 본창을 읽고 있어 원인은 가리지 못했다). 그 방은 읽음 처리됐을 수 있으니 보고에 적는다. 보이는 쪽은 목록 이름 옆 ▼ 그림(`AXImage` 설명 `common icon triangledown dark`)의 x가 「오픈채팅」 단추 x보다 크면 오픈채팅이다(실측 채팅 127·오픈채팅 211, 단추 152). **단추의 AXHelp 「채팅 목록 전환」은 목록을 바꿔도 그대로 남을 때가 있어 판정에 쓰지 않는다**(2026-11-18 실측: 목록은 0.3초 안에 바뀌었는데 도움말은 어느 쪽이든 「오픈채팅」 단추에 붙어 있었다). 출력 `listSide`(처음 쪽)·`listSwitched`(바꾼 쪽)·`listRestored`(되돌렸는지). 바꾼 뒤 ▼가 옮겨 가지 않으면 `LIST_NOT_SWITCHED`. ▼ 설명의 `dark`는 어두운 화면에서 본 값이라 스크립트는 `common icon triangledown`으로 시작하는지만 본다.
- **이름 없는 단체방은 멤버 순서를 무시하고 비교한다.** 제목이 멤버 이름을 쉼표로 이은 것이라 아카이브와 목록·창의 순서가 다를 수 있다(DB에 순서 정보 없음). 쉼표가 있는 이름끼리는 멤버 묶음을 정렬해 비교하고(`sameTitle`), 종류 말(「오픈채팅, 」·「나와의 채팅, 」·「팀채팅, 」)은 떼고 비교한다. 이름이 맞는 채팅 창이 둘 이상이면 `AMBIGUOUS_WINDOWS`로 멈춘다(글도 같다, 2026-12-22부터).
- **본창 검색칸에 글자가 남아 있으면 목록이 걸러져 방을 못 찾는다.** 글자만 비우면 목록이 걸러진 채 남을 때가 있어(2026-12-22), 비운 뒤 「검색」 단추로 검색칸을 닫고 찾은 다음 글자를 되돌린다(출력 `searchCleared`·`searchRestored`). 카톡이 맨 앞이면 사용자가 찾는 중일 수 있어 `SEARCH_FILTERED`로 멈춘다.
- **같은 이름 줄이 둘이면 `AMBIGUOUS`로 멈춘다.** 흔한 경우는 나와의 채팅 — 줄 이름이 내 이름이라 내 오픈프로필 줄과 겹친다. `--open-hint "badge me"`(나와의 채팅)나 `"badge openchat room"`(오픈채팅)으로 고른다. 예전에는 줄의 배지 이미지 설명이었는데 카톡 26.10은 그 그림을 내주지 않아(2026-12-23), 줄 이름 앞의 방 종류로 맞춰 본다. 힌트는 줄 미리보기 글(줄 안 `textArea`)에도 맞춰 본다.
- 오픈프로필로 온 1:1 대화는 본창 줄 이름이 내 오픈프로필 이름이고, 그 줄의 「채팅방 열기」는 대화 창이 아니라 제목 없는 「오픈프로필 대화 목록」 창을 연다. 진짜 대화 창 제목은 상대 이름이다. 이때는 `kakao-open-ui.js <상대 이름> open "" <내 오픈프로필 이름>`(4번째 인자 via)으로 목록 창을 거쳐 연다(이 판에서는 따로 시험하지 않았다).
- **창을 열면 그 방의 안 읽은 글이 읽음 처리된다**(상대 화면의 숫자 1이 사라진다). 남의 1:1 방을 시험으로 열지 않는다.

### 8-3. 답장 — `kakao-reply-ui.js` (`--reply-to <원글 logId>`)

- 원글은 DB에서 내용·작성자를 읽어 화면 말풍선과 맞춘다. 대화 표의 말풍선(`AXTextArea`) 값이 원글과 **똑같은 것이 정확히 하나**일 때 진행한다. 글자 글(type 1·26)과 사진(2·27)·동영상(3)·파일(18)이 된다.
- **같은 내용 글이 둘 이상이거나 원글이 사진·동영상·파일이면 앞뒤 글로 자리를 정한다.** `kakao-send.py`가 DB에서 원글 앞뒤 글 5개씩을 `T:<글>`(글자 글)·`M`(사진·동영상·파일)로 넘기고, UI 스크립트는 표의 후보 말풍선마다 앞뒤 글을 같은 꼴로 읽어 맞춘다. 볼 수 있는 앞뒤가 전부 같고 합쳐 2개 이상 맞는 자리가 **하나**일 때만 그 말풍선을 고른다. 둘 이상이면 `TARGET_AMBIGUOUS`. 출력 `ctx.scores`는 `[후보 자리, 맞은 앞 글 수, 맞은 뒤 글 수]`다. 날짜 줄·입장 안내처럼 글칸도 「공유」 단추도 없는 행은 양쪽 다 뺀다.
- 표에서 사진·동영상·파일 말풍선은 글칸 없이 `AXButton 공유` + `AXImage`만 있는 행이다. 메뉴는 그 행의 칸(`AXCell`)에 `AXShowMenu`로 연다. 답장 인용은 「사진」·「동영상」·「파일: <파일 이름>」처럼 보여, 그중 하나(파일은 DB `attachment.name`)가 들어 있는지 본다.
- 말풍선 값도 `tb.rows.uiElements.textAreas.value()`로 한 번에 읽는다(줄마다 읽으면 130줄에 37초).
- 표에서 원글이 안 보이면 먼저 스크롤 막대를 1(맨 아래)로 내려 다시 본다 — 창이 위로 올라가 있으면 표에 최신 글이 빠져 있어서, 바쁜 방의 몇 분 전 글도 `TARGET_NOT_ON_SCREEN`이 났다(출력 `bottomFirst`). 그래도 안 보이면 **돋보기(대화 내 검색)**로 찾는다: 창 머리의 `AXButton 검색`을 누르면 `텍스트 필드 검색` 칸이 생기고, 값을 넣고 `AXConfirm`하면 카톡이 그 글 근처 한 묶음(실측 54줄)만 불러와 그 글로 옮긴다. 검색어는 원글 첫 줄 앞 30자인데, 그 방 DB에서 그 말이 든 글이 하나뿐일 때만 쓴다(검색은 가장 최근 것으로 간다). 원글이 같은 내용 글이거나 사진·파일이면 앞뒤 8개 안에서 그런 옆 글을 골라 검색한다(출력 `search`·`anchor`). 실측으로 400줄 넘게 위인 18일 전 글이 맨 위 넘기기로 120초, 돋보기로 17초 걸렸다. **검색 칸이 열린 채 검색어만 바꾸면 이동하지 않는다** — `검색` 단추를 한 번 눌러 닫고 다시 연 뒤 넣는다. 검색 뒤 표에는 그 묶음만 남아 막대를 1로 옮겨도 최신 글이 안 오므로, 끝나면 칸을 닫고 `AXButton 최하단으로`를 `AXPress`한다(동작 목록에는 없어도 눌린다). 검색으로도 안 나오면 최신 글로 돌려놓고 막대 값을 0(맨 위)으로 옮겨 이전 기록을 더 불러온다(최대 5번). **`AXScrollUpByPage`는 이 표에서 아무 일도 안 한다.** `close`·`restore`와 보낸 뒤에는 검색 칸을 닫고 최신 글·맨 아래로 돌려 놓는다.
- **표에는 화면 밖 말풍선도 들어 있는데, 화면 밖 말풍선에는 `AXShowMenu`가 메뉴를 안 띄운다.** 첫 번째는 스크롤 막대 값 = (말풍선 위 − 표 위 + 말풍선 높이/2 − 영역 높이/2) / (표 높이 − 영역 높이)로 옮긴다. **표가 커지면(천 줄 안팎) 막대 값과 표 높이가 비례하지 않아** 이 계산이 계속 빗나간다(막대 0.99→0.607에 표가 표 높이보다 더 움직인 실측). 그래서 두 번째부터는 방금 움직인 거리(표 y 변화 ÷ 막대 값 변화)로 남은 거리를 나눠 다시 옮긴다(최대 8번, 넘으면 `TARGET_NOT_VISIBLE`).
- 말풍선 메뉴: 1:1·일반방은 「답장」, **오픈채팅은 「댓글」**만 있다. 누른 뒤 입력칸 위 인용이 원글 앞부분(앞 10자 이상, 또는 첫 줄이 10자보다 짧은 여러 줄 글이면 첫 줄 전체)과 같고 머리글이 「<작성자>에게 답장」(내 글이면 「나에게 답장」)인지 다시 보고, 아니면 닫고 멈춘다. 답장 상태 입력칸 설명은 「답장 메시지 입력」, 답장 닫기 단추 설명은 「닫기」(창 닫기 단추는 「닫기 버튼」이라 정확히 비교한다).
- 전송 직전에 답장 상태가 풀렸으면 보통 글로 나가므로 멈춘다. 판정은 DB로만: 새 글이 type 26 + `attachment.src_logId`=원글이거나 scope 3 + `threadId`=원글(§5 오픈채팅 스레드). 원글이 이미 스레드 댓글(scope 3)이면 새 글이 그 스레드 뿌리 `threadId`로 들어갈 수 있어 그것도 답장으로 본다(`threadId(root)`).
- 값 지우기가 한 번에 안 먹을 때가 있다(긴 글의 앞 14자만 읽힌 뒤 지우기가 빗나가 다음 보내기가 `BOX_NOT_EMPTY`로 줄줄이 막혔다). 그래서 두 UI 스크립트는 지운 뒤 다시 읽어 0자가 될 때까지 최대 4번 지우고, `clear`는 넣다 만 우리 글(원고의 앞부분)도 우리 것으로 보고 지운다. 남이 친 글은 여전히 지우지 않는다. 뒷정리를 시험하려면 `KAKAO_FAULT=partial`(넣은 뒤 일부러 앞 14자만 남김)을 환경에 넣고 `--dry-run`.
- **`--reply-fallback`**: 답장을 못 붙이면(원글이 화면·DB에서 안 보이거나, 인용·머리글이 다르거나, 메뉴에 「답장」이 안 나오는 등) 답장을 닫고 입력칸 0자·내 새 글 0개를 확인한 뒤 같은 글을 답장을 빼고 보낸다. 끝 줄에 `REPLY_FALLBACK=<이유>`가 붙어 끝 줄만 봐도 답장이 아닌 것을 안다. 입력칸에 남이 친 글이 있거나(`BOX_NOT_EMPTY`) 답장이 이미 열려 있으면(`REPLY_ALREADY_OPEN`) 대신 보내지 않고 멈춘다. 이 옵션을 안 주면 예전처럼 `FAIL`로 멈춘다 — 답장이냐 아니냐가 중요한 글이면 붙이지 않는다.

### 8-4. 진짜 멘션 — `kakao-mention-ui.js` (`--mention <이름>`)

- **붙여 넣은 「@이름」 글자는 멘션이 아니다.** 입력칸에서 「@」를 쳐서 뜨는 고르기 창에서 사람을 골라야 칩(입력칸 값에 U+FFFC 한 글자)이 생기고, DB `attachment.mentions`에 user_id가 들어간다.
- 순서: 대상 창을 그 앱의 주 창(`AXMain`)으로 → 입력칸 초점 → Shift+2 키 이벤트를 **카톡 PID에만**(`CGEventPostToPid`, 창을 앞으로 올리지 않는다) → 고르기 창(입력칸 위 두 번째 표) → 이름을 `AXSelectedText`로 넣어 거른다(입력기를 거치지 않아 한글도 그대로) → 이름이 똑같은 줄이 정확히 하나일 때만 선택 → **Return 직전에 고르기 창을 새로 읽어** 그 줄이 여전히 하나이고 선택돼 있는지, 입력칸에 이름이 남았는지 다시 본다 → Return → 칩 수가 늘었는지 확인 → 글을 `AXSelectedText`로 이어 붙인다(값을 통째로 바꾸면 칩이 지워진다).
- **PID로 보낸 키는 그 앱의 주 창으로 간다.** 입력칸 초점만 주고 키를 보내면 「@」가 다른 방 입력칸에 들어간다(2026-10-31 실측: 다른 창이 주 창일 때 그 창 입력칸에 「@」가 쌓였다). 그래서 키 전에 대상 창을 `AXMain`으로 만들고, 안 되면 `WINDOW_NOT_MAIN`으로 멈춘다.
- Return 직전 재확인은 실제 사고에서 나왔다: 사람이 많은 방에서 「@이름」 글자만 그대로 나갔다. 고르기 창이 다시 걸러지는 사이 Return이 입력칸에 들어간 것으로 보인다. 출력의 `returned`(보낸 Return 수)가 0이 아닌데 실패했으면 `kakao-send.py`가 DB에서 내 새 글을 찾아 `FAIL LEAKED`로 알린다.
- 1:1 방·나와의 채팅에는 고르기 창이 뜨지 않는다(`PICKER_NOT_SHOWN`). 이름은 그 방에 보이는 이름 그대로 쓴다.

### 8-5. 다른 카톡 앱(복제본 등) — `--bundle-id`, `--pid`

- 모든 UI 스크립트(`kakao-send-ui.js`·`kakao-attach-ui.js`·`kakao-clip-ui.js`·`kakao-open-ui.js`·`kakao-reply-ui.js`·`kakao-mention-ui.js`)는 환경변수 `KAKAO_BUNDLE_ID`(기본 `com.kakao.KakaoTalkMac`)·`KAKAO_PID`로 대상 앱을 고른다. `kakao-send.py`의 `--bundle-id`·`--pid`가 이 둘을 넘긴다.
- `--pid`를 주면 그 PID 하나만 건드리고, 그 PID의 번들 ID가 `--bundle-id`(없으면 기본값)와 다르면 `WRONG_APP`으로 멈춘다. 같은 맥에서 두 카톡(본 계정·에이전트 계정)을 띄울 때 엉뚱한 계정으로 보내지 않게 하는 장치다. PID 없이 번들 ID로 찾을 때 그 앱이 둘 이상이면 `APP_COUNT`.
- DB 확인은 그 앱 계정의 DB여야 한다 — `KAKAO_DB_KEY`·`KAKAO_DB_PATH`·`KAKAO_USER_ID`를 그 계정 값으로 준다(§7). 복제한 앱은 컨테이너 경로가 달라 DB 경로도 다르다.
- 시험 전송은 그 계정의 나와의 채팅에만 한다(남에게 안 나간다). 다른 방은 `--dry-run`과 이미 열린 창까지만.

### 8-6. 카카오 이모티콘 — `--emoticon <path>` (`kakao-emoticon-ui.js` + `aside_cu.py`)

- `path`는 DB 이모티콘 글(`type` 6·12·20·25)의 `attachment.path` 그대로다: `<상품번호>.emot_<순번>.<확장자>`(예 `2222021.emot_003.png`). 작은 그림은 `https://item.kakaocdn.net/dw/<상품번호>.thum_<순번>.png`(PNG 210×210)로 받을 수 있다.
- 순서: 채팅 창의 「이모티콘 ⌘E」 AXPress로 이모티콘 창을 연다 → 그 상품의 탭을 고른다 → 순번 칸을 누른다 → 채팅 창 「전송」 AXPress → DB 새 글의 path가 요청과 같은지 본다(`EMOTICON_OK`) → 이모티콘 창을 닫는다.
- **탭·칸을 누르는 것만 Aside Computer Use로 한다.** 이모티콘 창의 탭·칸에는 접근성 누르기 동작이 없고, 격자의 `AXSelectedChildren`을 바꾸면 선택 표시만 될 뿐 입력칸에 붙지 않는다. 카톡 PID로 보낸 마우스 클릭·Return도 뒤에 있는 창에서는 먹지 않았다(2026-11-18 캡처로 확인). `aside_cu.py`가 `aside mcp --computer-use --app <번들 ID>`를 띄워 repl 도구로 `app.click(<요소 번호>)`를 부른다 — 모델을 거치지 않고, 맨 앞 앱·창 순서는 그대로였다. 필요한 것: Aside 앱과 CLI, Computer Use 켜짐(`aside settings computer-use enable`). 없으면 `FAIL ASIDE_…`.
- Aside는 화면이 바뀌면 앞서 받은 요소 번호를 거절하고(「That element changed since your last state」), 화면 밖 요소는 누르지 않는다(「no visible click bounds」). 그래서 누를 때마다 상태를 새로 읽고, 탭 줄은 「다음」·「이전」 단추로 넘기고, 격자는 스크롤 막대 값으로 내린다.
- **탭에는 이름이 없다.** 카톡이 지금 고른 탭의 상품번호를 DB `NTSetting`의 `emoticon.selecteditemid`에 바로 적으므로, 탭을 하나씩 누르며 그 값이 원하는 상품번호가 될 때까지 찾는다. 찾은 만큼 `~/.cache/kakaocli-skill/emoticon-tabs.json`에 적어 다음부터 바로 간다(탭 27개를 처음 다 훑을 때 약 22초, 표가 있으면 보내기까지 5.8초). 이모티콘 목록이 바뀌면 `emoticon_keyboard_revision`이 바뀌어 다시 찾는다. 이 맥 이모티콘 창에 없는 상품(폰에서만 쓴 것, 기간이 끝난 것)은 `EMOTICON_ITEM_NOT_OWNED`.
- **격자 칸 순서 = 이모티콘 순번**(셋째 칸 = `emot_003`, DB로 확인). 격자는 보이는 칸 근처만 접근성 트리에 올리므로(처음 20칸) 스크롤하면 「트리의 몇 번째 칸」과 순번이 어긋난다. `kakao-emoticon-ui.js <창 제목> cells [스크롤 값]`이 칸마다 실제 번호(`AXIndex`)와 화면 안에 있는지를 읽고, 원하는 번호가 보일 때만 그 자리의 칸을 누른다(순번 22번은 12.3초).
- 입력칸에 글이 있거나(`BOX_NOT_EMPTY`) 이미 붙은 사진·이모티콘이 있으면(`ALREADY_ATTACHED` — 입력칸이 비었는데 「전송」이 켜져 있다) 시작하지 않는다. `--dry-run`은 탭과 칸을 찾는 데까지만 하고 누르지 않는다.
- Aside는 MCP 서버마다 대화 목록에 「Aside CLI Computer Use」 세션을 하나 남긴다 — `aside_cu.py`가 끝날 때 이번에 새로 생긴 세션을 보관(archive)한다.
- `이모티콘`·`미니 이모티콘`·`다음`·`이전`과 Aside가 찍는 역할 이름(`스크롤 영역`·`이미지`·`스크롤 막대`·`버튼`)은 한국어 화면에서 확인한 값이다.

### 8-7. 이미 보낸 내 글 고치기 — `scripts/kakao-edit.py` (+ `kakao-edit-ax.swift`)

명단·공지처럼 내용이 바뀌는 글을 새로 올리지 않고 그 자리에서 고칠 때 쓴다. 말풍선 메뉴의 「수정」을 눌러 글 전체를 새 글로 바꾸고, DB의 그 글이 새 글과 같은지 본다.

```bash
export KAKAO_ENV_FILE=~/.config/<이름>/secrets.env      # KAKAO_USER_ID 필요
python3 scripts/kakao-edit.py --chat-id <CHAT_ID> --post <logId> --expect-members <인원> --file new.txt --base now.txt           # 미리보기(기본)
python3 scripts/kakao-edit.py --chat-id <CHAT_ID> --post <logId> --expect-members <인원> --file new.txt --base now.txt --apply   # 실제 수정
```

1. 지금 글 전체를 DB에서 읽어 `now.txt`로 두고, 고친 글 **전체**를 `new.txt`로 쓴다(바뀐 부분만 넣으면 나머지가 사라진다).
2. 방 창을 열어 둔다(`kakao-send.py --open-only`, §8-2). 미리보기로 바뀔 줄을 보고 사용자에게 보여 준다. 미리보기도 말풍선을 찾느라 창을 스크롤할 수 있다.
3. `--apply`는 한 번만. 끝 줄 `EDIT_OK`만 성공이다.

- **승인:** 수정도 밖으로 나가는 일이다. 사용자가 정한 글과 내용만 고친다. 「계속 갱신해」처럼 맡겼으면 그 글과 정한 범위 안에서만 하고, 반드시 `--base`를 준다 — 그사이 사용자가 직접 고쳤으면 덮지 않고 `POST_CHANGED_SINCE_BASE`로 멈춘다.
- **화면 전에 보는 것:** 인원, 내 글인지, 글자 글인지(지운 글 제외), 24시간 안인지, `--base`와 같은지, 그 방에 같은 글이 하나뿐인지.
- **화면에서 보는 것:** 같은 제목 창이 하나이고 인원이 같은지, 입력칸이 비었는지, 원문과 똑같은 말풍선이 하나인지, 메뉴에 이름이 정확히 「수정」인 항목이 하나인지, 「메시지 수정」 표시와 입력칸 원문, 넣은 뒤의 글. 하나라도 다르면 「닫기」로 취소한다. **같은 메뉴에 「모두에게서 삭제」가 있으니 순서나 좌표로 누르지 않는다.**
- **누른 뒤 보는 것:** DB 글이 새 글과 같고 `revision`이 늘었는지, 수정 대신 새 글로 나가지 않았는지, 지워진 글이 없는지, 입력칸이 비었는지.
- 메뉴는 `AXCancel`로 닫히지 않는다. 메뉴가 떠 있을 때만 카톡 PID에 Esc를 보낸다. 메뉴를 열기 전에는 사용자가 손을 뗄 때까지 최대 60초 기다린다(`USER_BUSY`).
- **제한:** 카톡 맥 26.10.0, 한국어 화면에서만 확인했다. 글자 글만, 3,900자까지. 보낸 지 24시간 안에만 고칠 수 있다고 알려져 있고(직접 확인하지는 않았다) 도구도 그 뒤에는 멈춘다. `--bundle-id`·`--pid`(§8-5)는 지원하지 않는다. `swiftc`(Xcode 명령줄 도구)와 손쉬운 사용 권한이 있어야 한다.
- 고치기 전 글은 `~/.local/state/kakaocli-skill/edit/`에 남는다(권한 600). 대화 내용이므로 저장소에 넣지 않는다. 되돌리려면 그 파일로 다시 수정하되 이것도 승인받는다.
- `kakao-send.py`와 동시에 돌리지 않는다. 잠금은 수정끼리만 막는다.

| 끝 줄 | 뜻과 할 일 |
|---|---|
| `NO_TITLE`·`WINDOW_NOT_OPEN` | `--window`로 창 제목을 준다 / 창을 연 뒤 다시 |
| `BOX_NOT_EMPTY`·`NOT_PLAIN_BOX`·`ALREADY_EDITING` | 사용자가 쓰던 글이나 답장·수정 상태가 있다. 건드리지 말고 알린다 |
| `TARGET_NOT_FOUND`·`TARGET_AMBIGUOUS`·`SAME_TEXT_ELSEWHERE` | 글을 하나로 못 정했다. 고치지 않았다 |
| `NO_EDIT_ITEM` | 메뉴에 「수정」이 없다. 다른 항목을 누르지 말고 멈춰서 알린다 |
| `EDIT_STATE_NOT_CONFIRMED`·`NEW_TEXT_NOT_CONFIRMED` | 취소했다. 출력 `stillEditing`이 `true`이거나 `boxLeft`가 0이 아니면 창을 먼저 본다 |
| `NOT_IN_DB`·`AX_NO_RESULT`·`DB_CHECK_FAILED`·`EDITED_BUT_…` | 고쳐졌을 수도 있다. **다시 하지 말고** 방의 글을 먼저 본다 |

---

## 점검

- [ ] 전체 디스크 접근 권한을 줬는가
- [ ] 빈 계정 해시(`31bca020...`)를 골라내고 활성 해시를 썼는가
- [ ] 조회를 `kakao_db.py`(§7)로 했는가 — kakaocli에 `--key`를 넘기면 열쇠가 프로세스 명령줄(`ps`·`pgrep -f`)에 보인다(§4)
- [ ] 키를 화면에 찍지 않았는가 — `--key`를 안 받는 스크립트(`extract-photos.py`)에 넘겨 usage 에러로 새지 않았는가. 샜다면 세션 .jsonl 치환까지 했는가(§4)
- [ ] 타임스탬프를 KST로 변환했는가 (`--json`은 UTC, `query`는 `'+9 hours'`)
- [ ] `text`가 `null`인 행을 방어했는가
- [ ] 발신자 이름이 필요하면 `NTUser` 조인을 썼는가
- [ ] **`GROUP BY m.logId`로 묶었는가** (안 묶으면 건수가 몇 배로 부풀려진다)
- [ ] 반복 조회라면 `KAKAO_DB_KEY`·`KAKAO_DB_PATH`를 env 파일(권한 600)에 두고 `--db`를 넘겼는가, 파일 내용을 화면에 찍지 않았는가(§7)
- [ ] 오픈채팅에서 누가 누구에게 답했는지 판정할 때 순서가 아니라 `scope=3`·`threadId`를 봤는가(§5)
- [ ] 큰 ID를 JS로 받는다면 `CAST(... AS TEXT)`로 받았는가, 보내는 중 임시 줄(`logId` INT64 최대)을 뺐는가(§5)
- [ ] 보낼 때 창이 열려 있고 입력칸이 비었는가, 실제 전송에 `--send`를 붙였는가, 처음이면 `--dry-run`부터, 성공은 `SENT_OK`(DB 확인)로만 판단했는가, 글은 `CONTENT SAME`까지 봤고 보낼 파일을 직전에 새로 썼는가(§8)
- [ ] 사진·파일은 `--photo`·`--attach`로 보냈는가(`--file`은 글), 시험 전송은 나와의 채팅에만 했는가(§8-1)
- [ ] 이모티콘은 `EMOTICON_OK`(DB path가 요청과 같음)로 판단했는가, Aside Computer Use가 켜져 있는가(§8-6)
- [ ] 창을 열기 전에 그 방이 남의 1:1 방이 아닌지 봤는가(열면 읽음 처리된다), 같은 이름 줄은 `--open-hint`로 골랐는가(§8-2)
- [ ] 답장은 `REPLY_OK`(DB 연결)로, 멘션은 `MENTION_OK`(DB mentions)로 판단했는가 — 「@이름」 글자를 붙여 넣지 않았는가(§8-3·8-4)
- [ ] 보낸 글 수정은 사용자가 정한 글과 내용인가, `--base`를 줬는가, `EDIT_OK`로만 판단했는가(§8-7)
- [ ] 카톡을 둘 띄웠다면 `--bundle-id`·`--pid`와 그 계정 DB 값을 맞췄는가(§8-5)
- [ ] 이 기기 값(user ID·chatId·방 이름)을 SKILL.md가 아니라 `LOCAL.md`에 적었는가(§6)
- [ ] 사진을 찾고 있다면 — 로컬/Cache.db 말고 `scripts/extract-photos.py`(NTChatMessage type=2·27)로 받았는가. 4일 지난 건 410이라 사용자 캡처로 넘겼는가(§5)
