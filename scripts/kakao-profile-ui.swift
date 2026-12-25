// 이미 열린 단체방 창의 「대화상대」 목록에서 이름이 하나로 정해지는 사람의 프로필을 열고, 1:1 채팅 창을 연다.
// 사용: kakao-profile-ui <단체방 창 제목> <이름> <look|open> [add]
//   look : 프로필을 열어 이름과 버튼만 읽는다. 아무 버튼도 누르지 않는다.
//   open : 「1:1 채팅」을 한 번 누른다. 친구가 아니면 add를 줬을 때만 「친구 추가」를 한 번 누르고 이어서 연다.
// 프로필 팝오버는 접근성에 안 보이고 카톡이 앞에 있을 때만 떠 있다. 그래서 한 번 앞으로 온 동안 화면 글자를 읽어(Vision) 끝까지 처리한다.
// 글을 입력하거나 보내지 않는다. 화면 그림은 읽고 바로 지운다. 출력: 한 줄 JSON {ok, step, ...}
import AppKit
import ApplicationServices
import Vision

let argv = CommandLine.arguments
var ms: [String: Int] = [:]
var info: [String: Any] = [:]
let t0 = Date()
func lap(_ k: String) { ms[k] = Int(Date().timeIntervalSince(t0) * 1000) }
var restore: () -> Void = {}
func done(_ ok: Bool, _ step: String) -> Never {
  restore(); lap("end")
  info["ok"] = ok; info["step"] = step; info["ms"] = ms
  print(String(data: try! JSONSerialization.data(withJSONObject: info, options: [.sortedKeys]), encoding: .utf8)!)
  exit(ok ? 0 : 1)
}
guard argv.count >= 4, ["look", "open"].contains(argv[3]) else { done(false, "USAGE") }
let title = argv[1], want = argv[2], mode = argv[3], mayAdd = argv.count > 4 && argv[4] == "add"
let bundle = ProcessInfo.processInfo.environment["KAKAO_BUNDLE_ID"] ?? "com.kakao.KakaoTalkMac"
let running = NSRunningApplication.runningApplications(withBundleIdentifier: bundle)
guard running.count == 1 else { done(false, "APP_COUNT") }
let kakao = running[0], pid = kakao.processIdentifier
let app = AXUIElementCreateApplication(pid)
AXUIElementSetMessagingTimeout(app, 5)

func get(_ e: AXUIElement, _ n: String) -> AnyObject? { var r: CFTypeRef?; return AXUIElementCopyAttributeValue(e, n as CFString, &r) == .success ? r : nil }
func str(_ e: AXUIElement, _ n: String) -> String { (get(e, n) as? String) ?? "" }
func kids(_ e: AXUIElement) -> [AXUIElement] { (get(e, "AXChildren") as? [AXUIElement]) ?? [] }
func role(_ e: AXUIElement) -> String { str(e, "AXRole") }
func windows() -> [AXUIElement] { (get(app, "AXWindows") as? [AXUIElement]) ?? [] }
func same(_ a: String, _ b: String) -> Bool { a.precomposedStringWithCanonicalMapping == b.precomposedStringWithCanonicalMapping }
/// 글자와 숫자만 남긴다(버튼 그림이 「2+ 」, 연필이 「>」로 읽힌다).
func plain(_ s: String) -> String { String(s.precomposedStringWithCanonicalMapping.filter { $0.isLetter || $0.isNumber }) }
func until<T>(_ sec: Double, _ f: () -> T?) -> T? {
  let end = Date().addingTimeInterval(sec)
  while true { if let v = f() { return v }; if Date() > end { return nil }; usleep(80_000) }
}

let hits = windows().filter { same(str($0, "AXTitle"), title) }
guard hits.count == 1 else { done(false, hits.isEmpty ? "WINDOW_NOT_OPEN" : "AMBIGUOUS_WINDOWS") }
let room = hits[0]
guard !windows().contains(where: { same(str($0, "AXTitle"), want) }) else { done(false, "SAME_NAME_WINDOW") }

func recognize(_ im: CGImage) -> [VNRecognizedTextObservation] {
  let q = VNRecognizeTextRequest()
  q.recognitionLevel = .accurate; q.recognitionLanguages = ["ko-KR", "en-US"]; q.usesLanguageCorrection = false
  try? VNImageRequestHandler(cgImage: im).perform([q])
  return q.results ?? []
}
// 새로 컴파일한 뒤 첫 글자 읽기는 25초쯤 걸린다(2026-12-25 실측). 카톡을 앞으로 가져오기 전에 빈 그림으로 미리 준비한다.
let warm = DispatchGroup()
DispatchQueue.global().async(group: warm) {
  let c = CGContext(data: nil, width: 200, height: 60, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
  c.setFillColor(.white); c.fill(CGRect(x: 0, y: 0, width: 200, height: 60))
  let line = CTLineCreateWithAttributedString(NSAttributedString(string: "채팅 1:1", attributes: [.font: NSFont.systemFont(ofSize: 28)]))
  c.textPosition = CGPoint(x: 20, y: 20); CTLineDraw(line, c)
  _ = recognize(c.makeImage()!)
}

// 1. 대화상대 목록 → 이름으로 거르기
func popover() -> AXUIElement? {
  for b in kids(room) where role(b) == "AXButton" { if let p = kids(b).first(where: { role($0) == "AXPopover" }) { return p } }
  return nil
}
func table(_ p: AXUIElement) -> AXUIElement? { kids(p).first { role($0) == "AXScrollArea" }.flatMap { kids($0).first { role($0) == "AXTable" } } }
if popover() == nil {
  let b = kids(room).filter { role($0) == "AXButton" && str($0, "AXTitle").hasPrefix("대화상대 ") }
  guard b.count == 1 else { done(false, "NO_MEMBER_BUTTON") }
  AXUIElementPerformAction(b[0], "AXPress" as CFString)
}
guard let pop = until(4, popover), let list = until(2, { table(pop) }),
      let field = kids(pop).first(where: { role($0) == "AXTextField" }) else { done(false, "NO_ROSTER") }
restore = { if let p = popover() { AXUIElementPerformAction(p, "AXCancel" as CFString) } }
func cell(_ r: AXUIElement) -> AXUIElement? { kids(r).first }
func rowName(_ r: AXUIElement) -> String { cell(r).flatMap { kids($0).first { role($0) == "AXStaticText" } }.map { str($0, "AXValue") } ?? "" }
func rows() -> [AXUIElement] { (get(list, "AXRows") as? [AXUIElement]) ?? [] }
let total = until(3, { () -> Int? in let n = rows().count; return n > 0 ? n : nil }) ?? 0
AXUIElementSetAttributeValue(field, "AXFocused" as CFString, true as CFTypeRef)
usleep(150_000)
AXUIElementSetAttributeValue(field, "AXValue" as CFString, want as CFTypeRef)
// 거른 결과가 두 번 이어서 같을 때까지 본다
var last = -1
let found: [AXUIElement] = until(4) { () -> [AXUIElement]? in
  let r = rows(); defer { last = r.count; usleep(200_000) }
  let named = r.filter { !rowName($0).isEmpty }
  return r.count == last && !named.isEmpty && named.allSatisfy({ plain(rowName($0)).contains(plain(want)) }) ? named : nil
} ?? []
let exact = found.filter { same(rowName($0), want) }
info["roster"] = total; info["matches"] = found.count
lap("roster")
guard exact.count == 1, found.count == 1 else { done(false, exact.isEmpty ? "NAME_NOT_IN_ROSTER" : "NAME_NOT_UNIQUE") }
let buttons = kids(cell(exact[0])!).filter { role($0) == "AXButton" && str($0, "AXDescription") == "프로필" }
guard buttons.count == 1 else { done(false, "NO_PROFILE_BUTTON") }

warm.wait(); lap("ocr_ready")

// 2. 사용자가 손을 뗀 뒤 카톡을 앞으로
let idleEnd = Date().addingTimeInterval(40)
while CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: CGEventType(rawValue: ~0)!) < 3 {
  if Date() > idleEnd { done(false, "USER_ACTIVE") }
  usleep(200_000)
}
lap("idle")
let front = NSWorkspace.shared.frontmostApplication, mouse = CGEvent(source: nil)!.location
let closeRoster = restore
restore = {
  closeRoster(); CGWarpMouseCursorPosition(mouse)
  if let f = front, f.processIdentifier != pid { f.activate() }
}
AXUIElementPerformAction(room, "AXRaise" as CFString)
AXUIElementSetAttributeValue(app, "AXFrontmost" as CFString, true as CFTypeRef)
_ = until(2) { () -> Bool? in kakao.isActive || NSWorkspace.shared.frontmostApplication?.processIdentifier == pid ? true : nil }
usleep(300_000)

func screen() -> [[String: Any]] { (CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]]) ?? [] }
func rect(_ w: [String: Any]) -> CGRect { CGRect(dictionaryRepresentation: w["kCGWindowBounds"] as! CFDictionary)! }
func num(_ w: [String: Any]) -> Int { (w["kCGWindowNumber"] as? Int) ?? 0 }
func ours(_ w: [String: Any]) -> Bool { (w["kCGWindowOwnerPID"] as? Int) == Int(pid) }
/// 이 점을 맨 위에서 덮은 창. 카톡 창이 아니면 누르지 않는다(알림 배너 등).
func top(_ q: CGPoint) -> [String: Any]? { screen().first { ((($0["kCGWindowLayer"] as? Int) ?? 0) < 25) && rect($0).contains(q) } }
func click(_ q: CGPoint) {
  guard let w = top(q), ours(w) else {
    info["by"] = (top(q)?["kCGWindowOwnerName"] as? String) ?? ""
    done(false, "COVERED")
  }
  for (type, count) in [(CGEventType.mouseMoved, 0), (.leftMouseDown, 1), (.leftMouseUp, 1)] {
    let ev = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: q, mouseButton: .left)!
    if count > 0 { ev.setIntegerValueField(.mouseEventClickState, value: 1) }
    ev.post(tap: .cghidEventTap); usleep(60_000)
  }
}

// 3. 프로필 열기. 누르기 직전에 그 점의 요소가 고른 줄의 프로필 버튼인지 다시 본다
var p = CGPoint.zero, z = CGSize.zero
guard let pv = get(buttons[0], "AXPosition"), let sv = get(buttons[0], "AXSize") else { done(false, "NO_POSITION") }
AXValueGetValue(pv as! AXValue, .cgPoint, &p); AXValueGetValue(sv as! AXValue, .cgSize, &z)
let at = CGPoint(x: p.x + z.width / 2, y: p.y + z.height / 2)
var under: AXUIElement?
AXUIElementCopyElementAtPosition(app, Float(at.x), Float(at.y), &under)
guard let u = under, CFEqual(u, buttons[0]), same(rowName(exact[0]), want) else { done(false, "ROW_MOVED") }
let before = Set(screen().filter(ours).map(num))
click(at)
func profile() -> [String: Any]? {
  let c = screen().filter { ours($0) && !before.contains(num($0)) && rect($0).width > 300 && rect($0).height > 400 }
  return c.count == 1 ? c[0] : nil
}
struct Seen { let text: String; let at: CGPoint }
func read(_ w: [String: Any]) -> [Seen] {
  let r = rect(w), f = NSTemporaryDirectory() + UUID().uuidString + ".png"
  defer { try? FileManager.default.removeItem(atPath: f) }
  let sh = Process()
  sh.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
  sh.arguments = ["-x", "-R\(Int(r.minX)),\(Int(r.minY)),\(Int(r.width)),\(Int(r.height))", f]
  guard (try? sh.run()) != nil else { return [] }
  sh.waitUntilExit()
  guard let im = NSImage(contentsOfFile: f)?.cgImage(forProposedRect: nil, context: nil, hints: nil) else { return [] }
  return recognize(im).compactMap { o in
    o.topCandidates(1).first.map { Seen(text: $0.string, at: CGPoint(x: r.minX + o.boundingBox.midX * r.width, y: r.minY + (1 - o.boundingBox.midY) * r.height)) }
  }
}
/// 프로필에서 이름이 맞을 때만 버튼 위치를 돌려준다. 버튼 글자가 정확히 한 곳일 때만.
func button(_ seen: [Seen], _ label: String) -> CGPoint? {
  guard seen.contains(where: { plain($0.text) == plain(want) }) else { return nil }
  let b = seen.filter { let t = plain($0.text); return t.hasSuffix(plain(label)) && t.count <= plain(label).count + 2 }
  return b.count == 1 ? b[0].at : nil
}
guard until(3, profile) != nil else { done(false, "NO_PROFILE") }
usleep(400_000)  // 여는 움직임이 멎을 때까지
let chat = "1:1 채팅", add = "친구 추가"
var chatAt: CGPoint?, addAt: CGPoint?
let ready: Bool? = until(4) {
  guard let w = profile() else { return nil }
  let s = read(w); chatAt = button(s, chat); addAt = button(s, add)
  return (chatAt == nil) != (addAt == nil) ? true : nil
}
lap("profile")
guard ready == true else { done(false, "PROFILE_NOT_READ") }
info["friend"] = chatAt != nil
if mode == "look" { done(true, "LOOKED") }

// 4. 친구 추가(허락했을 때만, 한 번) → 1:1 채팅(한 번)
if let q = addAt {
  guard mayAdd else { done(false, "NOT_FRIEND") }
  info["addPressed"] = true
  click(q)
  // 한도 경고 등으로 버튼이 안 바뀌면 다시 누르지 않고 멈춘다
  chatAt = until(5) { profile().flatMap { button(read($0), chat) } }
  lap("added")
  guard chatAt != nil else { done(false, "ADD_UNCONFIRMED") }
}
let old = windows()
info["chatPressed"] = true
click(chatAt!)
let opened = until(5) { () -> AXUIElement? in
  let n = windows().filter { w in !old.contains { CFEqual($0, w) } }
  return n.count == 1 && same(str(n[0], "AXTitle"), want) ? n[0] : nil
}
lap("window")
guard let w = opened else { done(false, "CHAT_NOT_OPENED") }
func texts(_ e: AXUIElement, _ d: Int) -> [String] { [str(e, "AXValue")] + (d > 0 ? kids(e).flatMap { texts($0, d - 1) } : []) }
info["empty"] = until(2) { () -> Bool? in texts(w, 2).contains { $0.contains("대화를 시작해 보세요") } ? true : nil } ?? false
done(true, "OPENED")
