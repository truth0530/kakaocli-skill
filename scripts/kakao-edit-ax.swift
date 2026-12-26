// 열린 카톡 방 창에서 내 글 하나를 「수정」으로 고친다. kakao-edit.py 가 부른다. 표준입력 JSON: title, members, orig, new, mode(check|probe|apply)
// 마우스·클립보드를 쓰지 않는다. 메뉴에서는 이름이 정확히 「수정」인 항목만 누른다. 키는 메뉴가 떠 있는 채 남았을 때의 Esc 하나뿐이다.
import Cocoa
import ApplicationServices
let t0 = Date(); var marks: [[Any]] = []; var last = t0; var out: [String: Any] = [:]
func mark(_ n: String) { let d = Date(); marks.append([n, (d.timeIntervalSince(last) * 1000).rounded() / 1000]); last = d }
func finish(_ step: String, _ ok: Bool = false) -> Never {
  out["step"] = step; out["ok"] = ok; out["marks"] = marks
  print(String(data: try! JSONSerialization.data(withJSONObject: out), encoding: .utf8)!); exit(ok ? 0 : 1)
}
func at(_ e: AXUIElement, _ a: String) -> CFTypeRef? { var v: CFTypeRef?; return AXUIElementCopyAttributeValue(e, a as CFString, &v) == .success ? v : nil }
func kids(_ e: AXUIElement, _ a: String = "AXChildren") -> [AXUIElement] { (at(e, a) as? [AXUIElement]) ?? [] }
func str(_ e: AXUIElement, _ a: String) -> String { (at(e, a) as? String) ?? "" }
func norm(_ s: String) -> String { s.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n") }
func same(_ a: String, _ b: String) -> Bool { Array(norm(a).utf8) == Array(norm(b).utf8) }  // 스위프트 == 는 자모 조합이 달라도 같다고 본다
func rect(_ e: AXUIElement) -> CGRect {
  var p = CGPoint.zero, s = CGSize.zero
  if let v = at(e, "AXPosition") { AXValueGetValue(v as! AXValue, .cgPoint, &p) }
  if let v = at(e, "AXSize") { AXValueGetValue(v as! AXValue, .cgSize, &s) }
  return CGRect(origin: p, size: s)
}
@discardableResult func act(_ e: AXUIElement, _ a: String) -> AXError { AXUIElementPerformAction(e, a as CFString) }
func wait(_ sec: Double, _ f: () -> Bool) -> Bool { let end = Date().addingTimeInterval(sec); repeat { if f() { return true }; usleep(30_000) } while Date() < end; return f() }
func idle() -> Double { CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: CGEventType(rawValue: ~0)!) }

guard let inp = try? JSONSerialization.jsonObject(with: FileHandle.standardInput.readDataToEndOfFile()) as? [String: Any],
  let title = inp["title"] as? String, let members = inp["members"] as? Int, let orig = inp["orig"] as? String,
  let new = inp["new"] as? String, let mode = inp["mode"] as? String, ["check", "probe", "apply"].contains(mode) else { finish("BAD_INPUT") }
guard AXIsProcessTrusted() else { finish("NO_ACCESSIBILITY") }
let apps = NSRunningApplication.runningApplications(withBundleIdentifier: "com.kakao.KakaoTalkMac")
guard apps.count == 1 else { finish("APP_COUNT_\(apps.count)") }
let pid = apps[0].processIdentifier, app = AXUIElementCreateApplication(pid)
AXUIElementSetMessagingTimeout(app, 5)
let wins = kids(app, "AXWindows").filter { str($0, "AXTitle").precomposedStringWithCanonicalMapping == title.precomposedStringWithCanonicalMapping }
guard wins.count == 1 else { finish(wins.isEmpty ? "WINDOW_NOT_OPEN" : "AMBIGUOUS_WINDOWS") }
let w = wins[0]
func top(_ role: String) -> [AXUIElement] { kids(w).filter { str($0, "AXRole") == role } }
guard top("AXButton").contains(where: { str($0, "AXTitle") == "대화상대 \(members)명" || str($0, "AXDescription") == "대화상대 \(members)명" }) else { finish("WINDOW_MEMBERS_DIFFER") }
func boxes() -> [AXUIElement] { top("AXScrollArea").flatMap { kids($0).filter { str($0, "AXRole") == "AXTextArea" } } }
func editing() -> Bool { top("AXStaticText").filter { str($0, "AXValue") == "메시지 수정" }.count == 1 }
func editBox() -> AXUIElement? { let b = boxes(); return b.count == 1 && str(b[0], "AXDescription") == "수정 메시지 입력" ? b[0] : nil }
func plainEmpty() -> String? {
  let b = boxes(); if editing() { return "ALREADY_EDITING" }
  guard b.count == 1, str(b[0], "AXDescription") == "메시지 입력" else { return "NOT_PLAIN_BOX" }  // 답장 상태 등
  return str(b[0], "AXValue").isEmpty ? nil : "BOX_NOT_EMPTY"
}
if let e = plainEmpty() { finish(e) }
mark("창·입력칸")

guard let area = top("AXScrollArea").first(where: { kids($0).contains { str($0, "AXRole") == "AXTable" } }),
  let table = kids(area).first(where: { str($0, "AXRole") == "AXTable" }) else { finish("NO_TABLE") }
let bar = at(area, "AXVerticalScrollBar").map { $0 as! AXUIElement }
func barVal() -> Double { (bar.flatMap { at($0, "AXValue") } as? NSNumber)?.doubleValue ?? 1 }
func setBar(_ v: Double) { if let b = bar { AXUIElementSetAttributeValue(b, "AXValue" as CFString, NSNumber(value: max(0, min(1, v)))) } }
let bar0 = barVal(); var moved = false
var rows = 0
func find() -> [AXUIElement] {
  let rs = kids(table, "AXRows"); rows = rs.count; var hit: [AXUIElement] = []
  for r in rs { for c in kids(r) { for t in kids(c) where str(t, "AXRole") == "AXTextArea" && same(str(t, "AXValue"), orig) { hit.append(t) } } }
  return hit
}
func restoreScroll() { if moved { setBar(pages == 0 ? bar0 : 1) } }
var pages = 0
func stop(_ s: String, _ ok: Bool = false) -> Never { restoreScroll(); out["rows"] = rows; out["pages"] = pages; finish(s, ok) }
var hits = find()
if hits.isEmpty && bar0 < 0.999 { moved = true; setBar(1); _ = wait(1) { hits = find(); return !hits.isEmpty } }
while hits.isEmpty && pages < 12 {  // 맨 위로 올리면 예전 글을 더 불러온다
  let n = rows; moved = true; pages += 1; setBar(0.02); usleep(60_000); setBar(0)
  _ = wait(2) { kids(table, "AXRows").count != n }
  hits = find(); if hits.isEmpty && rows == n { break }
}
mark("말풍선 찾기")
if hits.count != 1 { stop(hits.isEmpty ? "TARGET_NOT_FOUND" : "TARGET_AMBIGUOUS") }
let b = hits[0]
func visible() -> Bool { let r = rect(b), a = rect(area).insetBy(dx: 0, dy: 40); return r.height > 0 && ((r.midY > a.minY && r.midY < a.maxY) || (r.minY <= a.minY && r.maxY >= a.maxY)) }
var px: Double? = nil
for _ in 0..<10 where !visible() {
  let tr = rect(table), a = rect(area), r = rect(b), cur = barVal(); moved = true
  setBar(px == nil || px == 0 ? Double((r.midY - tr.minY - a.height / 2) / max(1, tr.height - a.height)) : cur + Double(a.midY - r.midY) / px!)
  _ = wait(0.4) { rect(table).minY != tr.minY }; usleep(60_000)
  let dv = barVal() - cur, dy = Double(rect(table).minY - tr.minY); if abs(dv) > 1e-6 && dy != 0 { px = dy / dv }
}
guard visible() else { stop("TARGET_NOT_VISIBLE") }
guard visible(), same(str(b, "AXValue"), orig) else { stop("TARGET_MOVED") }
mark("화면에 맞추기")
if mode == "check" { stop("CHECK_OK", true) }

func menusOpen() -> Bool {
  ((CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]]) ?? []).contains { ($0["kCGWindowOwnerPID"] as? Int32) == pid && ($0["kCGWindowLayer"] as? Int) == 101 }
}
func closeMenu() {  // AXCancel 은 안 닫힌다(12-26 실측). 화면에 뜨는 것이 접근성보다 늦으므로 뜰 때까지 본 뒤, 떠 있을 때만 Esc
  _ = wait(1) { menusOpen() }
  for _ in 0..<3 where menusOpen() {
    for d in [true, false] { CGEvent(keyboardEventSource: nil, virtualKey: 53, keyDown: d)?.postToPid(pid) }
    _ = wait(0.7) { !menusOpen() }
  }
  usleep(200_000); out["menuLeft"] = menusOpen()
}
if menusOpen() { stop("MENU_ALREADY_OPEN") }
// 메뉴가 뜬 순간 사용자가 친 키가 메뉴로 가지 않게, 손을 뗀 때를 기다린다
if !wait(60, { idle() >= 1.5 }) { stop("USER_BUSY") }
mark("손 뗄 때까지 기다림")
if let e = plainEmpty() { stop(e) }
guard same(str(b, "AXValue"), orig), visible() else { stop("TARGET_MOVED") }
AXUIElementSetMessagingTimeout(b, 0.25)  // 메뉴가 떠 있는 동안 답이 안 와서 끝까지 기다리는 것을 막는다
act(b, "AXShowMenu"); AXUIElementSetMessagingTimeout(b, 5)
var items: [AXUIElement] = []
_ = wait(3) { if let m = kids(b).first(where: { str($0, "AXRole") == "AXMenu" }) { items = kids(m) }; return items.contains { str($0, "AXTitle") == "수정" } }
let ed = items.filter { str($0, "AXTitle") == "수정" }
if ed.count != 1 || (at(ed[0], "AXEnabled") as? Bool) != true || !same(str(b, "AXValue"), orig) {
  out["menu"] = items.map { str($0, "AXTitle") }.filter { !$0.isEmpty }; closeMenu(); stop("NO_EDIT_ITEM")
}
mark("메뉴 열기")
if mode == "probe" && (inp["menuOnly"] as? Bool) == true { closeMenu(); mark("메뉴 닫기"); stop(menusOpen() ? "MENU_LEFT_OPEN" : "MENU_PROBE_OK", !menusOpen()) }
AXUIElementSetMessagingTimeout(ed[0], 0.5); act(ed[0], "AXPress")
var eb: AXUIElement? = nil
let opened = wait(3) { eb = editBox(); return eb != nil && editing() && same(str(eb!, "AXValue"), orig) }
func cancel(_ s: String, _ ok: Bool = false) -> Never {
  if !editing() || menusOpen() { closeMenu() }
  if editing(), let c = top("AXButton").first(where: { str($0, "AXDescription") == "닫기" }) { act(c, "AXPress"); _ = wait(2) { !editing() } }
  // 수정 상태가 풀린 뒤 우리가 넣은 글이 보통 입력칸에 남았으면 지운다(보내질 글이 남지 않게)
  if !editing(), let x = boxes().first, boxes().count == 1, !str(x, "AXValue").isEmpty, same(str(x, "AXValue"), new) || same(str(x, "AXValue"), orig) { AXUIElementSetAttributeValue(x, "AXValue" as CFString, "" as CFString) }
  out["stillEditing"] = editing(); out["boxLeft"] = boxes().map { str($0, "AXValue").count }; mark("취소"); stop(s, ok)
}
if !opened { cancel("EDIT_STATE_NOT_CONFIRMED") }
mark("수정 상태·원문 확인")
if mode == "probe" { cancel("PROBE_OK", true) }
AXUIElementSetAttributeValue(eb!, "AXValue" as CFString, new as CFString)
var save: [AXUIElement] = []
let ready = wait(2) {
  guard let x = editBox(), editing(), same(str(x, "AXValue"), new) else { return false }
  save = top("AXButton").filter { str($0, "AXTitle") == "수정" }
  return save.count == 1 && (at(save[0], "AXEnabled") as? Bool) == true && !top("AXButton").contains { str($0, "AXTitle") == "전송" }
}
if !ready { cancel("NEW_TEXT_NOT_CONFIRMED") }
mark("새 글 넣기·확인")
AXUIElementSetMessagingTimeout(save[0], 2); act(save[0], "AXPress"); out["pressed"] = true
let closed = wait(5) { !editing() }
out["boxLeft"] = boxes().map { str($0, "AXValue").count }
mark("완료 누르기")
stop(closed ? "PRESSED" : "PRESSED_BUT_STILL_EDITING", closed)
