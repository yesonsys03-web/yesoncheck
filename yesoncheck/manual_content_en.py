"""English text of the user manual (Help → User guide) — mirrors manual_content.PAGES block for block (no Qt, data only).

`manual_content`(한글)의 쪽·블록을 **같은 차례·같은 모양**으로 옮긴 영어 글. 한쪽을 고치면 다른 쪽도 함께 고칠 것 —
서로 같아야 하는 것: 쪽 key와 차례, 블록 종류와 차례, 닻, 그림 이름, 그림 설명 수(그림 위의 번호 표지와 짝), 단축키 표의 줄 수,
표의 줄·칸 수, 목록 항목 수, 글 안의 링크 대상(`[[쪽/닻|글]]`의 쪽·닻), `{키}`, 화면 글자 표시 `{{키}}`.
`Page`와 `RELEASES_KEY`는 `manual_content`의 것을 그대로 씀(여기서 다시 정하지 않음). `GROUPS`는 한글 `GROUPS`와 같은 자리끼리 짝.

화면 글자 규칙 (2026-11-16 UI 개편 PR 4부터 — 메인 창은 한국어 / English 두 언어):
- 메인 창의 이름(메뉴·재생 줄·사이드바·도구 패널·우클릭 메뉴·Settings 항목 …)은 한글 쪽과 **같은 `{{키}}`** 로 적음 — English 화면
  글자가 글자 표(`ui_text`)에서 나와 굵게 보임. 따로 굵게 하거나 한글 이름을 덧붙이지 않음. 한글 쪽이 `{{키}}` 없이 적은 메인 창 이름은
  (표시가 서로 같아야 하므로) English 화면 글자를 손으로 적음(주석 패널의 `Tool · Color` — 글자 표의 글에 쌍점이 붙어 있어 표시로 쓰지 않음). 값 자리가 든 글(개수 줄
  `3 sequences`, 정렬 단추 `Sort: Name ▾`, fps 칸의 `real`)도 English 화면의 글로.
- 딸린 창(OCR 검토 창·북마크 관리 창·내보내기 창·알림 창 …)의 이름은 화면에 한글로 남으므로 **한글 그대로** 적고, 그 쪽에서 처음 나올 때
  괄호 안에 영어 뜻을 붙임. 메인 창과 같은 낱말이 든 이름(북마크 관리 창의 ‘폴더 열기’, ‘모두 닫고 업데이트’ …)은 ‘…’ 안에 적음 — 가드
  시험(`test_english_manual_has_no_korean_main_window_text`)이 ‘…’ 안은 보지 않음.
- Settings의 `언어 (Language)`는 두 언어에서 같은 글이라 그대로.
- OS의 화면 글자(Finder·Windows — 앱이 아니라 OS 언어를 따름)는 거꾸로 **영어를 앞에, 한글을 괄호에**: `Open With (다음으로 열기)`·
  `Settings (설정)` — 영문 매뉴얼을 읽는 사람의 OS는 영문일 가능성이 큼.
- 키 표시(`{N}`, 단축키 표의 "F (ㄹ)")는 한글 쪽과 같은 글자. 한글 낱말이 든 키만 옮김("마우스 휠" → "Mouse wheel").
- 코드 표시 안의 자리 이름(`<이름>.mov` → `<name>.mov`)은 옮김.
"""
from yesoncheck.manual_content import Page

RELEASES_TITLE = "Release notes"
RELEASES_GROUP = "Reference"
RELEASES_LEAD = "What changed in each version. The newest version is at the top."

GROUPS = ("Getting started", "Viewing & playback", "Lists & files", "Review tools", "Settings & management", "Reference")

PAGES = (
    Page("start", "Getting started", "Getting started",
         "YesonCheck is a player for reviewing videos and image sequences frame by frame. A/B comparison, revision annotations, "
         "and splitting animatics with OCR or cut detection are all done in one window.",
         (
             ("h", "Screen layout", "screen"),
             ("fig", "overview", "Main window (with the annotation panel open)", (
                 "**Menus** — {{menu.file}}, {{menu.view}}, {{menu.playback}}, {{menu.compare}}, {{menu.tools}}, **Settings** and **Help**. "
                 "On Mac they are in the menu bar at the top of the screen. → [[start/menus|Menus]]",
                 "**Sidebar** — choosing a show, the folder and bookmark buttons, the video list (Mov, Seq and All tabs) and the "
                 "button for playing selected videos. → [[sidebar]]",
                 "**Video area** — where the video is shown. Use the mouse wheel to step one frame at a time; when zoomed in, drag "
                 "to pan. Right-click it for all the menus. → [[view]]",
                 "**Tool panel** — {{panel.annotation}} and {{panel.ocr}}. Open and close it with {{transport.annotate}} or "
                 "{{transport.ocr}} on the playback bar, or with {N}.",
                 "**Time slider** — click or drag to move; hover the mouse over it to preview the picture at that position.",
                 "**Playback bar** — file name, playback buttons, frame number, time, fps, the screenshot button and the wipe and panel toggles, volume. → [[playback]]",
             )),
             ("h", "Menus", "menus"),
             ("fig", "menus", "The Playback menu opened", ()),
             ("p", "The menu bar has {{menu.file}} · {{menu.view}} · {{menu.playback}} · {{menu.compare}} · {{menu.tools}} · "
                   "**Settings** · **Help**. The parentheses at the end of an item show its shortcut — you can just press the key without "
                   "opening the menu ({Enter} only while the list has focus). Right-clicking the video area brings up all the same menus too. → [[view/context|Right-click menu]]"),
             ("table", ("Menu", "What it contains"), (
                 ("{{menu.file}}", "Open video A and B, open a folder, add and manage bookmarks"),
                 ("{{menu.view}}", "Fit, original size, zoom in and out, full screen, hide controls, theme, file name text → [[view]]"),
                 ("{{menu.playback}}", "Play/pause, step one frame, go to start and end, loop playback, play the selected videos in a "
                                       "row → [[playback]]"),
                 ("{{menu.compare}}", "Enable wipe, X axis and Y axis → [[compare]]"),
                 ("{{menu.tools}}", "{{menu.tools.pencil}}, {{menu.tools.screenshot}}, Annotation panel, OCR panel, open/close the tool panel, manage show paths → [[annotations]] · "
                                    "[[ocr]]"),
                 ("Settings · Help", "Settings, and the user guide and updates → [[settings]] · [[update]]"),
             )),
             ("h", "Opening videos", "open"),
             ("table", ("How", "Result"), (
                 ("Drop files onto the window",
                  "One file opens in A; two files open in A and B. With three or more, the first file opens in A. Every dropped "
                  "file is also added to the Mov list (the list you have stays, and a video already in it is not added again)."),
                 ("Drop a folder onto the window",
                  "The list is **replaced** by the videos in that folder and the first video opens in A. The folder is also added "
                  "to the bookmarks automatically."),
                 ("Drop onto the Mov list",
                  "The files are only added to the list, not opened (the video you are viewing and the list stay as they are)."),
                 ("{{menu.file}} → {{menu.file.open_a}} · {{menu.file.open_b}}", "Choose a file and open it in A or B. Opening B also turns on the wipe and the left/right split."),
                 ("Click in the list", "That video opens in A. Use {↑} {↓} to step through the videos one by one."),
                 ("**A** · **B** buttons on a list row", "When turned on (in the {{menu.compare}} menu), they appear on the row under the mouse. **A** is the same as a click; **B** opens it in B and turns on the wipe. → [[sidebar/ab|A·B buttons]]"),
                 ("Choose show → season → job", "Loads the video list of that job (a feature specific to Yeson's in-house workflow). "
                                                "→ [[library/works|Choosing a show]]"),
                 ("Double-click in Finder or File Explorer",
                  "A new window opens with that video in A and adds it to the Mov list. → [[windows]]"),
                 ("A single frame of an image sequence", "The whole sequence that the frame belongs to opens. → [[sequences]]"),
             )),
             ("h", "Basic review workflow", "flow"),
             ("steps", (
                 "Choose show → season → job (for Yeson's in-house work), or drop a folder onto the window.",
                 "Click a video in the list. Use {↑} {↓} to move on to the next video.",
                 "Press {Space} to play, and use {←} {→} or the mouse wheel to go one frame at a time.",
                 "If something needs fixing, open the {{panel.annotation}} panel with {{transport.annotate}} on the playback bar and "
                 "mark it on the video. → [[annotations]]",
                 "Use {{annot.export}} to create a video that includes the annotations, and pass it on.",
             )),
             ("tip", "You can open this manual again at any time with {F1} or Help → {{help.manual}}. For a quick look at the "
                     "shortcuts only, see the [[shortcuts]] page."),
         )),
    Page("install", "Installation", "Getting started",
         "How to install YesonCheck on a new computer. Once it is installed, the app tells you about each new version and downloads and installs it.",
         (
             ("h", "Download", "download"),
             ("p", "The installers for each version are on the Releases page on GitHub (`github.com/yesonsys03-web/yesoncheck/releases`). "
                   "The one marked **Latest** is the newest version."),
             ("table", ("Computer", "File"), (
                 ("Windows", "`YesonCheck_Setup_<version>.exe`"),
                 ("Mac (Apple Silicon)", "`YesonCheck_Autocut_AppleSilicon_<version>.dmg`"),
                 ("Mac (Intel)", "`YesonCheck_Autocut_Intel_<version>.dmg`"),
             )),
             ("p", "The Mac version needs macOS 12.3 or later. To see which file you need, open Apple menu → **About This Mac** "
                   "(이 Mac에 관하여): if **Chip** shows something like Apple M1 or M2, it is Apple Silicon; if **Processor** shows Intel, it is Intel."),
             ("h", "Windows", "windows"),
             ("steps", (
                 "Run the downloaded `YesonCheck_Setup_<version>.exe`. It installs without administrator rights (no UAC prompt).",
                 "The default install folder is `C:\\YesonCheck` (right under the system drive) — it is best to keep it. Some features such as OCR "
                 "fail in a path that contains non-ASCII characters (such as Korean) or spaces. If that folder cannot be created on the PC, choose "
                 "another folder you can write to whose whole path has no non-ASCII characters or spaces — but not inside "
                 "`%LOCALAPPDATA%\\YesonCheck`, the app's settings and log folder: an app installed there cannot be updated.",
                 "You can choose **Create a desktop shortcut**. A **Yeson Checker** entry is added to the Start menu.",
                 "If you finish with ‘Yeson Checker 실행’ (Run Yeson Checker) checked on the last screen, the app starts right away.",
             )),
             ("p", "Running the installer again on a PC where it is already installed installs over the same folder, and your settings stay."),
             ("warn", "To hear the sound of videos, also install **K-Lite Codec Pack** (the Basic edition is enough). Without it the picture shows "
                      "but there is no sound. → [[playback/sound|Sound]]"),
             ("h", "Mac", "mac"),
             ("steps", (
                 "Double-click the downloaded `.dmg` to open it.",
                 "In the window that opens, drag the `YesonCheck_Autocut_AppleSilicon` app (`YesonCheck_Autocut_Intel` for the Intel file) onto the "
                 "**Applications** folder next to it.",
                 "Open the app from the **Applications** folder in Finder (응용 프로그램 on a Korean Mac). An app opened directly inside the dmg "
                 "cannot install updates and cannot be set as the default app for videos.",
             )),
             ("note", "When you open an app downloaded from the internet or a messenger for the first time, macOS may block it — this app has no "
                      "Apple signature or notarization. After it is blocked once, click **Open Anyway** (그래도 열기) near the bottom of "
                      "**System Settings → Privacy & Security** (시스템 설정 → 개인정보 보호 및 보안) (on macOS 12: System Preferences → Security "
                      "& Privacy, General tab). Or run "
                      "`xattr -dr com.apple.quarantine /Applications/YesonCheck_Autocut_AppleSilicon.app` in Terminal (for Intel, end it with "
                      "`YesonCheck_Autocut_Intel.app`) and then open the app. From macOS 15, right-click → Open in Finder no longer gets past the block."),
             ("h", "After installing", "after"),
             ("list", (
                 "On a **Mac**, the first time you start it, YesonCheck asks once whether double-clicking a video (.mov, .mp4) should open it in "
                 "YesonCheck. → [[windows/default|Default app for videos]]",
                 "After that, when a new version comes out a notice bar appears at the top of the window; click it to download and install — you "
                 "do not need to reinstall by hand. → [[update]]",
                 "On a PC without Yeson's in-house shared settings folder (outside the company), everything works too. No notice "
                 "appears about the missing shared settings, and you choose shows by registering that PC's own shows. "
                 "→ [[library/local|Shows on a PC outside the company]]",
             )),
             ("h", "Uninstalling", "remove"),
             ("list", (
                 "**Windows** — remove **Yeson Checker** in Settings → Apps (설정 → 앱).",
                 "**Mac** — move the app in the Applications folder to the Trash.",
                 "Either way, settings and logs stay in your user folder, so they carry over if you install again.",
             )),
         )),
    Page("shortcuts", "Keyboard shortcuts", "Getting started",
         "Most of the review work can be done with the keyboard alone. The keys also work while the Korean input method is on — "
         "the character in parentheses is the same key on the Korean keyboard layout.",
         (
             ("h", "Playback · frame stepping", "play"),
             ("keys", (
                 ("Space", "Play / pause"),
                 (("←", ","), "Previous frame"),
                 (("→", "."), "Next frame"),
                 ("Home", "Stop and go to the first frame — while playing selected videos, stop at the start of the current "
                          "video; the playlist does not end"),
                 ("End", "Stop and go to the last frame"),
                 ("L (ㅣ)", "Loop playback on ↔ off"),
                 ("Mouse wheel", "Step one frame at a time — anywhere in the window except over the list (up = next, down = previous)"),
             )),
             ("h", "View", "view"),
             ("keys", (
                 (("+", "=", "2"), "Zoom in — around the position of the mouse cursor"),
                 (("-", "1"), "Zoom out"),
                 ("Ctrl+Wheel", "Zoom in / out (⌘+Wheel on Mac)"),
                 ("3", "Fit to window"),
                 ("4", "Original size (1:1)"),
                 ("Drag", "Pan the zoomed view"),
                 ("F (ㄹ)", "Full screen — including the controls"),
                 ("Shift+F", "Full screen — video only"),
                 ("V (ㅍ)", "Hide ↔ show all controls — while they are hidden, overlay controls appear on top of the video"),
                 ("N (ㅜ)", "Open ↔ close the tool panel (annotations, OCR) — the annotation panel the first time, after that the one "
                            "you used last"),
                 ("W (ㅈ)", "Wipe on ↔ off (when B is open)"),
                 ("T (ㅅ)", "Dark theme ↔ light theme"),
                 ("S (ㄴ)", "Screenshot — opens the frame for picking the region to capture. Inside the frame {Enter} or {S} copies, {Ctrl+S} (⌘+S on Mac) saves and {Esc} closes → [[annotations/screenshot|Screenshot]]"),
                 ("B (ㅠ)", "Show ↔ hide the file name and frame number text — during a wipe, B's appears too, at the bottom right"),
                 ("Ctrl+O", "Reset the position and size of the overlay controls (⌘+O on Mac)"),
             )),
             ("note", "After you click in the list and the list has focus, {T} and {B} do not respond. Click once on the video side "
                      "and then press the key (the other keys work even while the list has focus — {Home} and {End} also step to "
                      "the first or last frame, not to the first or last row of the list)."),
             ("h", "List (after clicking in the sidebar, while the list has focus)", "list"),
             ("keys", (
                 (("↑", "↓"), "Move to the item above / below and open it in A (Mov · Seq · All)"),
                 ("Enter", "Start playing the selected videos — plays them one after another (Mov · All)"),
                 ("\\", "Pause ↔ resume playing the selected videos — starts it if it is not running (Mov · All)"),
                 ("Ctrl+Click", "Add items to the selection one at a time (⌘+Click on Mac)"),
                 ("Shift+Click", "Select everything in between as well"),
             )),
             ("h", "App windows · other", "misc"),
             ("keys", (
                 ("O (ㅐ)", "Open video A"),
                 ("I (ㅑ)", "Open a folder"),
                 ("D (ㅇ)", "Turn pencil annotation mode on ↔ off — turning it on switches the tool to the pencil (separate from D in the OCR review window) → [[annotations/pencil|Pencil]]"),
                 ("Ctrl+Z", "Undo the last pencil stroke (only in annotation mode with the pencil tool; ⌘+Z on Mac)"),
                 ("Esc", "Turn annotation mode off — while a pencil stroke is being drawn, only that stroke is dropped (in a text field, Esc belongs to that field)"),
                 ("P (ㅔ)", "Open the bookmark manager window (if there are no bookmarks at all, only a notice appears)"),
                 ("R (ㄱ)", "Regenerate the thumbnails of the items selected in the list — same as {{side_menu.thumbnails}} in the "
                            "right-click menu on the Mov tab and {{side_menu.seq.thumbnails}} on the Seq tab; on the All tab, both "
                            "the selected videos and sequences"),
                 ("C (ㅊ)", "Copy the videos selected in the list to another folder — same as {{side_menu.copy}} in the right-click menu "
                            "(on the All tab, movs only; not available on the Seq tab)"),
                 ("J (ㅓ)", "Merge the videos selected in the list into one — same as {{side_menu.merge}} in the right-click menu "
                            "(on the All tab, movs only; not available on the Seq tab)"),
                 ("M (ㅡ)", "Show information about the item selected in the list — same as {{side_menu.info}} for a video and "
                            "{{side_menu.seq.info}} for a sequence"),
                 ("[", "Open the item selected in the list as video A — same as {{side_menu.open_a}} in the right-click menu (not during selected playback)"),
                 ("]", "Open the item selected in the list as video B and turn on the wipe — turns the wipe on if it is off and splits "
                       "left/right if neither split is on — if the same item is already open as B, turns the wipe off (B closes too) "
                       "(same as the **B** button on a list row — {{side_menu.open_b}} in the right-click menu only opens; not during "
                       "selected playback)"),
                 ("H (ㅗ)", "Open a scene in Harmony (in the sidebar: the selected item; in the video area: the video shown) — at {{harmony.current_version}}, with the Harmony "
                            "you last opened from the menu (at first the highest version — its line in {{harmony.menu}} ▸ in the "
                            "right-click menu ends with `(H)`) → [[sidebar/harmony|Opening the scene in Harmony]]"),
                 ("F5", "Refresh the list"),
                 ("F1", "User guide (this manual)"),
             )),
             ("h", "OCR review window", "review"),
             ("keys", (
                 ("D (ㅇ)", "선택한 구간 병합 (merge the selected segments)"),
                 ("X (ㅌ)", "선택 구간 삭제 (delete the selected segments)"),
                 ("R (ㄱ)", "전체 내보내기 (export all)"),
                 ("Space", "Play / pause the 프리뷰 영상 (preview video)"),
                 (("←", "→"), "Step the 프리뷰 영상 one frame at a time"),
                 ("Ctrl+Z", "실행 취소 (undo) — ⌘+Z on Mac"),
                 (("⌘+Shift+Z", "Ctrl+Y"), "다시 실행 (redo) — the first is for Mac, the second for Windows"),
                 ("Ctrl+Click", "Add segments to the selection one at a time (⌘+Click on Mac)"),
                 ("Shift+Click", "Select the segments in between as well"),
             )),
             ("h", "Bookmark manager window", "bookmarks"),
             ("keys", (
                 ("Double-click", "Open that folder"),
                 ("Enter", "Open the selected folder — while you are editing a path, save the edit"),
                 ("Esc", "Cancel editing the path"),
             )),
         )),
    Page("playback", "Playback and navigation", "Viewing & playback",
         "Play, step one frame at a time, and find the scene you want with the slider.",
         (
             ("fig", "playbar", "Playback bar and time slider", (
                 "**File name** — the file open in A. While the wipe is on, B's name is shown as well.",
                 "**Playback buttons** — go to start ({Home}) · step back one frame ({←}) · play/pause ({Space}) · step forward one "
                 "frame ({→}) · go to end ({End}). The go-to-start and go-to-end buttons stop playback.",
                 "{{transport.loop}} — after reaching the end, starts again from the beginning.",
                 "**Frame number** — the current frame (starting from 1) / the total number of frames and the length in feet and "
                 "frames (16 frames = 1 foot; `3F 00f` means 3 feet 0 frames). Click the box, type a number and press {Enter} to "
                 "go to that frame.",
                 "**Time · length** — current time / total length.",
                 "**fps** — the frame rate of the video. During playback, the speed actually achieved (`real`) is shown as well.",
                 "**Toggles** — {{transport.screenshot}} (click it for the frame that picks the region to capture — copy, drag, save → [[annotations/screenshot|Screenshot]]), "
                 "{{transport.wipe}}, {{transport.wipe.x}}, {{transport.wipe.y}}, {{transport.annotate}}, "
                 "{{transport.ocr}}. → [[compare]]",
                 "**Volume** — sound volume. In a narrow window only the icon remains.",
                 "**Time slider** — click to go to that position; drag to scrub through quickly.",
             )),
             ("h", "Playback", "play"),
             ("keys", (
                 ("Space", "Play / pause"),
                 (("←", ","), "Previous frame"),
                 (("→", "."), "Next frame"),
                 ("Home", "First frame"),
                 ("End", "Last frame"),
                 ("Mouse wheel", "Step one frame at a time (anywhere in the window except over the list)"),
             )),
             ("list", (
                 "Turn on the {{transport.loop}} button on the playback bar to repeat from the beginning after reaching the end.",
                 "The fps box on the playback bar shows the frame rate of the video.",
                 "If the `real` value in the fps box during playback is far below the original fps, playback is slow. The value is "
                 "measured once per second, so it fluctuates by about ±1; while playback is stopped and during the first second "
                 "after it starts, only the original FPS is shown.",
             )),
             ("h", "Going to a frame number", "frame"),
             ("p", "Click the frame box on the playback bar, type a number and press {Enter} to go to that frame. A number outside "
                   "the range goes to the nearest end, and {Esc} reverts the number you were typing. You can also click the box and "
                   "type a number during playback (playback does not stop)."),
             ("h", "Slider preview", "hover"),
             ("fig", "hover", "The cursor hovering over the time slider", (
                 "**Preview popup** — the picture and number of the frame at the cursor position. The number is the frame you go to "
                 "if you click there.",
                 "**Mouse cursor** — as you move it, the picture and number change with it.",
             )),
             ("p", "Hover the mouse cursor over a time slider (the slider at the bottom of the window or the slider in V mode) to "
                   "see the scene at that position before you click."),
             ("list", (
                 "The pictures are generated in the background **while you are idle** (not playing or navigating), after a video "
                 "is opened in A. Generation pauses while you play or drag the slider and, once you are idle again, continues from "
                 "where it stopped.",
                 "Positions that have not been generated yet show only the number and an empty box.",
                 "For videos longer than 500 frames, pictures are generated at intervals and the nearest scene is shown (the number "
                 "is exact). For long H.264 videos, approximate pictures appear first and are then replaced by exact ones.",
                 "Files larger than 4 GB show only the number, without a picture. The preview is not available for image sequences yet.",
                 "To turn it off, uncheck Settings → {{settings.hover_thumbs}} — it is on by default, and the setting is saved on "
                 "this PC only.",
             )),
             ("h", "Playing selected videos in a row", "playlist"),
             ("p", "Plays the videos selected in the list one after another."),
             ("steps", (
                 "Select several videos in the list — Ctrl+click (⌘+click on Mac) to add one at a time, Shift+click to include "
                 "everything in between.",
                 "Click the {{playlist.play}} button at the bottom of the sidebar, or press {Enter} in the list (it is also in the "
                 "{{menu.playback}} menu).",
                 "To pause or resume, click the same button or press {\\} — while playing, the button reads {{playlist.pause}}.",
                 "To finish, click the {{playlist.end}} button that appears below it — playback stops and returns to the first frame.",
             )),
             ("list", (
                 "Videos that are not on disk at that moment are skipped.",
                 "In the All tab, **only the videos (mov)** among the selected items are played and sequences are skipped. "
                 "Right-click → {{side_menu.all.select_movs}} selects only the videos.",
                 "In the Seq tab, the {{playlist.play}} button is disabled.",
                 "While the selected videos are playing, the go-to-start button on the playback bar ({Home}) stops and goes only to "
                 "the start of the current video — the playlist does not end, so playing again plays that video from the start and then moves on to the next one.",
             )),
             ("h", "Sound", "sound"),
             ("p", "Adjust it with the volume slider at the right end of the playback bar (hover the mouse over it to see the "
                   "percentage)."),
             ("warn", "On **Windows**, K-Lite Codec Pack (Basic) must be installed to hear the sound of a video. Without it, the "
                      "picture plays but there is no sound."),
         )),
    Page("view", "Viewing", "Viewing & playback",
         "Zooming, full screen, hiding the controls, themes, and the file name / frame number display.",
         (
             ("h", "Right-click menu", "context"),
             ("fig", "context_menu", "Right-clicking the video area", ()),
             ("p", "Right-click the video area and {{harmony.menu}} ▸ appears at the top (it opens the scene of the video shown in A in Harmony "
                   "→ [[sidebar/harmony|Opening the scene in Harmony]]); below the separator all the menus of the menu bar "
                   "({{menu.file}} … Help) appear — so every feature is "
                   "within reach even when the controls are hidden with {V} or the video is in video-only full screen."),
             ("h", "Zoom in · zoom out · pan", "zoom"),
             ("keys", (
                 (("+", "=", "2"), "Zoom in — around the position of the mouse cursor"),
                 (("-", "1"), "Zoom out"),
                 ("Ctrl+Wheel", "Zoom in / out (⌘+Wheel on Mac)"),
                 ("3", "Fit to window"),
                 ("4", "Original size (1:1)"),
                 ("Drag", "Pan the zoomed view"),
             )),
             ("h", "Full screen", "fullscreen"),
             ("keys", (
                 ("F (ㄹ)", "Full screen — including the controls"),
                 ("Shift+F", "Full screen — video only"),
             )),
             ("h", "Hiding the controls — V and N", "hide"),
             ("fig", "v_mode", "The controls hidden by pressing V", (
                 "**Overlay controls** — play button, frame number, file name, volume and slider. They float on top of the video.",
             )),
             ("list", (
                 "{V} — hides the sidebar and all the controls so that the video is shown larger. While they are hidden, play and "
                 "navigate with the overlay controls on top of the video. When the mouse leaves the video the overlay hides too, "
                 "and it reappears when the mouse comes back. Press {V} again to bring the controls back.",
                 "Drag the overlay controls to move them, drag their border to resize them, and use Ctrl+wheel to scale them up or "
                 "down. The size is remembered; the position returns to the bottom center every time they reappear. {Ctrl+O} resets "
                 "the size as well.",
                 "{N} — opens and closes the tool panel (annotations, OCR). The first time it opens the annotation panel; after "
                 "that, the panel you used last. Closing it keeps the annotation mode, the ROI and the values you entered.",
             )),
             ("h", "Theme", "theme"),
             ("p", "Press {T} to switch between the dark theme and the light theme."),
             ("h", "File name · frame number display (B)", "overlay"),
             ("fig", "overlay_text", "After pressing B — bottom left of the video", ()),
             ("p", "Press {B} to show `File: file name, Frame: current/total` at the bottom left of the video. Press it again to "
                   "hide it. The text appears at the same size regardless of the resolution."),
         )),
    Page("compare", "A/B comparison (wipe)", "Viewing & playback",
         "Overlay two videos in one view and compare them by moving a dividing line — between takes, or before and after a fix.",
         (
             ("fig", "wipe", "Comparing A (sketch) and B (colored) with a vertical wipe", (
                 "{{transport.wipe}} — turns the wipe on ({W}).",
                 "{{transport.wipe.x}} · {{transport.wipe.y}} — split left and right with a vertical line / split top and bottom "
                 "with a horizontal line. Both can be on at the same time.",
                 "**Wipe line** — drag it to move it. A is to the left of (above) the line and B is to the right of (below) it.",
                 "**File name** — while the wipe is on, the names of A and B are shown together.",
             )),
             ("h", "Steps", "steps"),
             ("steps", (
                 "Open a video in A.",
                 "Move the mouse over the list row of the video to open in B and click **B** (turn the sidebar A·B buttons on in "
                 "the {{menu.compare}} menu) — the wipe and the left/right split turn on, so the comparison is ready at once. "
                 "{{menu.file}} → {{menu.file.open_b}}, selecting it in the list and pressing {]}, and right-click → "
                 "{{side_menu.open_b}} do the same. Clicking **B** (or {]}) again on the same row turns the wipe off.",
                 "To split top/bottom, click {{transport.wipe.y}} on the playback bar (it can be on together with left/right). The "
                 "button that turns the wipe on and off is {{transport.wipe}} ({W}), and the {{menu.compare}} menu has the same items.",
                 "Drag the line on the video to compare.",
             )),
             ("h", "Things to know", "notes"),
             ("list", (
                 "If A and B have **different sizes (resolutions), the B area is black**. Compare videos of the same size.",
                 "**Turning the wipe off closes B.** When you turn it back on, the B area is black until you open a video as B ({]}).",
                 "**While you drag** the time slider, B follows A to the same frame if B is 1920×1080 or smaller. If it is larger "
                 "(4K, etc.), B stays on the last picture it read and is synced to the same frame as A when you release.",
                 "{←} {→} and the mouse wheel move **A and B together** (B goes to the same frame as A), and "
                 "clicking the time slider also syncs B to the same frame as A again.",
                 "Videos are compared only with videos, and image sequences only with sequences. If you open something of a "
                 "different kind from the other side, the other side is closed and the wipe is turned off.",
                 "Playing two 4K videos together makes the decoder do twice the work, so depending on the hardware playback may "
                 "not be real time.",
                 "The file name text (B key) is not cut off at the line even with the wipe on. When you view ProRes on Mac, A's "
                 "annotations are not cut off at the line either — they are visible over the B side as well.",
                 "If you turn on the file name and frame number text with the {B} key during a wipe, **B's text** also appears at the "
                 "bottom right of the video — like A's text it is not cut off at the wipe line, "
                 "and the number is B's own frame number. If the file names are long and the two texts would overlap, B's text "
                 "moves one line up.",
             )),
             ("fig", "wipe_labels", "After pressing {B} during a wipe — A's text at the bottom left, B's at the bottom right", ()),
         )),
    Page("sidebar", "Sidebar (video list)", "Lists & files",
         "The list of videos and sequences to review. Open and select items here, and do various tasks from the right-click menu.",
         (
             ("fig", "sidebar", "Sidebar", (
                 "{{sidebar.works}} — choose show → season → job to put that job's videos into the list (shown only on PCs that "
                 "have loaded the shows). → [[library/works|Shows]]",
                 "{{sidebar.open_folder}} · {{sidebar.bookmarks}} ▾ · {{sidebar.refresh}} — choose a folder and put the videos and "
                 "sequences in it into the list ({I}), or choose a file to bring in just that file / "
                 "{{sidebar.bookmark.add}} · {{sidebar.bookmark.manage}} "
                 "([[library/bookmarks|Bookmarks]]) / read the list again ({F5}).",
                 "{{sidebar.mode.list}} · {{sidebar.mode.thumb}} — change how the list looks.",
                 "**Mov · Seq · All tabs** — videos / image sequences / both. The button next to the All tab (`Name ▾` in the picture) is the **Sort** button. "
                 "→ [[sidebar/sort|Sorting]]",
                 "**Video list** — click an item to open it in A. Selected items are orange. When turned on, moving the mouse over a "
                 "row shows the **A**·**B** buttons at its right end. → [[sidebar/ab|A·B buttons]]",
                 "**Count line** — the number of items in the tab you are viewing, and how many of them are selected.",
                 "{{playlist.play}} — plays the selected videos one after another. → [[playback/playlist|Playing selected videos]]",
             )),
             ("h", "Tabs", "tabs"),
             ("table", None, (
                 ("Mov", "Video files."),
                 ("Seq", "Image sequences — one row per sequence. → [[sequences]]"),
                 ("All", "Videos and sequences in one list, in name order. Sequence names are shown in sky blue."),
             )),
             ("fig", "all_tab", "All tab — the sky-blue rows are image sequences", ()),
             ("h", "A·B buttons", "ab"),
             ("p", "Moving the mouse over a list row shows a blue **A** and a gold **B** button at the right end of that row. This works "
                   "in the Mov, Seq and All tabs and in thumbnail mode. They are off at first — turn them on and off with "
                   "{{menu.compare}} → {{menu.compare.ab_buttons}} (saved on this PC, so it stays the same next time)."),
             ("fig", "sidebar_ab", "With the mouse over a row — the **A**·**B** buttons at its right end", ()),
             ("list", (
                 "**A** — the same as clicking the row (selects it and opens it in A).",
                 "**B** — opens that video in B and leaves the selection as it is. If the wipe is off it is turned on, and if neither "
                 "the left/right nor the top/bottom split is on, the view is split left/right — the A|B comparison is ready at once. "
                 "→ [[compare]]",
                 "The **B** of the row that is currently open as B looks pressed — clicking it again turns the wipe off and closes B, "
                 "back to viewing A only (the {]} key does the same).",
                 "The {]} key, {{side_menu.open_b}} in the right-click menu and {{menu.file}} → {{menu.file.open_b}} also turn on "
                 "the wipe when they open B.",
                 "The buttons can cover the end of a long name — move the mouse away to see it again.",
                 "During selected playback the buttons are turned off (like a click in the list, they do not change the video).",
             )),
             ("h", "Count line", "count"),
             ("p", "Right below the list, the number of items in the tab you are viewing is shown; it follows the list as it changes."),
             ("list", (
                 "Items are counted per kind at the end of the name (a suffix of letters only, such as `_HD` or `_TX`; `Base` "
                 "when there is none), and the **versions/takes** (`TK1`, `v01`) within each kind are shown in parentheses. "
                 "Example: `450 items — Base 225 (TK1 225) · HD 225 (TK1 225)`",
                 "The Seq tab counts sequences, not frames. Example: `3 sequences`",
                 "The All tab shows the count per format on the first line (`10 items — mov 7 · png 3`) and the kinds and versions "
                 "on the second line.",
                 "When rows are selected in the list, the **number selected** comes before the total. Example: `12 of 450 items "
                 "selected — Base 225 (TK1 225) · HD 225 (TK1 225)` — only the selection in the list of the tab you are viewing "
                 "is counted (on the All tab, videos and sequences alike), and the numbers per kind and version are those of "
                 "the whole list, not of the selection.",
             )),
             ("h", "Sorting", "sort"),
             ("p", "Click the **Sort** button next to the All tab to choose the order of the list. The button reads `Sort: Name ▾` "
                   "when the sidebar is wide, and `Name ▾` or `↕` when it is narrow (hover the mouse over it to see the current "
                   "sort mode). Grouping by kind or version makes it easy to pick just one kind and play it in a row — click the "
                   "first row of the group, {Shift}+click the last row, then {{playlist.play}}."),
             ("table", ("Sort by", "Order"), (
                 ("{{sort.name}}", "Name order (the default)."),
                 ("{{sort.kind}}", "Groups items by the kind at the end of the name (a suffix of letters only, such as `_HD` or `_TX`). "
                                   "Names without a kind come first, then the kinds in name order. Within a group, items are in "
                                   "name order."),
                 ("{{sort.version}}", "Groups items by version/take number (`v01`, `TK2`). Names without a number come first, then "
                                      "in number order. Within a group, items are in name order."),
                 ("{{sort.time}}", "**Most recently modified files first** — re-rendered videos come to the top. The times are read "
                                   "when you choose {{sort.time}}, so to bring up something that was re-rendered after that, choose {{sort.time}} "
                                   "once more. For an image sequence, the time of its first frame file is used."),
             )),
             ("list", (
                 "The sort applies to the Mov, Seq and All tabs together. The up/down arrow keys and playing the selected videos "
                 "also follow the order shown.",
                 "The rules for reading the kind and version are the same as for the count line below the list — the groups in "
                 "the count line and the groups in the list refer to the same things.",
                 "The chosen sort is kept until you close the window (even if you change the job or the folder). When you start "
                 "the app again, it starts in name order.",
                 "When new videos come into a sorted list (refresh, drag and drop), they go into the place of their group.",
             )),
             ("h", "Take/version colors", "takes"),
             ("p", "When the take/version number at the end of a video name is 2 or higher, the text of that row is shown in a "
                   "different color for each number — retakes stand out at a glance. The rule for reading the number is the same "
                   "as for the count line."),
             ("list", (
                 "**Number 1** (`TK1`, `v01`) and names without a number use the default color; **number 2** is green, "
                 "**number 3** pink, **number 4** purple, **number 5** yellow-green — from number 6 on, the colors repeat "
                 "starting from green.",
                 "This applies to the videos in the Mov tab and the All tab. Image sequences in the All tab are sky blue "
                 "regardless of the take.",
                 "Text such as `TK2 6` or `v02 176` in the **count line** below the list has the same colors — there you can see "
                 "which color is which number.",
                 "For selected rows and the row being played while playing the selected videos (red), those colors take precedence.",
             )),
             ("h", "List mode and thumbnail mode", "thumbs"),
             ("fig", "thumbnails", "Thumbnail mode after clicking {{sidebar.mode.thumb}}", ()),
             ("list", (
                 "{{sidebar.mode.thumb}} — shows a thumbnail for each video. The first time, generating them takes a while, and "
                 "while they are being generated a progress bar below the list shows the progress. Click {{sidebar.mode.list}} to "
                 "go back.",
                 "If a thumbnail does not match its video, select the item and press {R}, or choose {{side_menu.thumbnails}} from the "
                 "right-click menu.",
                 "{{sidebar.refresh}} ({F5}) — syncs the list with the disk again (removes videos that are gone and adds new ones). "
                 "In thumbnail mode it also regenerates the thumbnails of videos that have become newer because they were "
                 "re-rendered.",
                 "When you go to another app and come back, the list is read again automatically.",
             )),
             ("h", "Right-click menu", "menu"),
             ("fig", "mov_menu", "The menu shown when you select a video and right-click", ()),
             ("table", None, (
                 ("{{side_menu.open_a}} · {{side_menu.open_b}}", "Opens that video in A or B."),
                 ("{{side_menu.merge}}",
                  "Joins the selected videos **in name order** and saves them as one file (.mov). Even if the size, aspect ratio, "
                  "frame rate or presence of sound differ, they are merged to match the first video (black bars if the aspect "
                  "ratio differs)."),
                 ("{{side_menu.copy}}", "Copies the selected files to another folder."),
                 ("{{side_menu.thumbnails}}", "Regenerates the thumbnails of the selected videos."),
                 ("{{side_menu.info}}", "Shows file information such as codec, resolution and frame count."),
                 ("Open with QuickTime Player", "Opens the selected videos in QuickTime Player (Mac only)."),
                 ("{{open_with.menu}} ▸", "Opens them with an app you have registered."),
                 ("{{harmony.menu}} ▸", "Opens the Harmony scene of the selected video in a Harmony installed on this PC (one entry per Harmony version)."),
             )),
             ("h", "Media info", "mediainfo"),
             ("fig", "media_info", "Media info window", ()),
             ("p", "Shows the codec (profile, tag), pixel format, color, resolution, frame rate and frame count, duration, bitrate, "
                   "audio tracks, container, file size and path. Click **Show Details** to see the raw ffprobe output; the text can "
                   "be selected with the mouse and copied."),
             ("h", "Opening with another app", "openwith"),
             ("list", (
                 "{{open_with.register}} — choose an `.app` on Mac or an `.exe` on Windows. You can register several apps, and "
                 "they appear in the menu in the order you registered them. Remove one with {{open_with.remove}} ▸.",
                 "For a video, the file itself is passed to the app; for a sequence, its **first frame file**.",
                 "If you select several items, a registered app is launched **separately for each file**. If there are more than "
                 "20, YesonCheck asks first.",
                 "Registered apps are saved **on this PC only**. If an app has been deleted or moved, it appears in the menu with "
                 "`(not found)` — remove it and register it again.",
             )),
             ("h", "Opening the scene in Harmony", "harmony"),
             ("fig", "harmony_menu", "Right-click a video in the sidebar and open {{harmony.menu}} ▸ → the Harmony version ▸ — the first line is the current version, the scene's versions follow (`*` marks the current version)", ()),
             ("list", (
                 "{{harmony.menu}} ▸ sits right below {{open_with.menu}} ▸ and has one entry for **each** Harmony version installed on "
                 "this PC. The scene opens ready to edit — if someone else has it open, Harmony tells you. Only one scene can be "
                 "opened at a time, so the item is disabled when you select several.",
                 "When the item is linked to one scene, each Harmony entry is itself a submenu — like Harmony's own open dialog, "
                 "{{harmony.current_version}} comes first (Harmony's current version), then the scene's versions (`<number> <name>`, "
                 "highest number first, `*` after the current one); the version you click is the one that opens. The versions are "
                 "read from the database each time the menu opens ({{harmony.versions_loading}} meanwhile, {{harmony.versions_failed}} "
                 "with the reason in the tooltip if they cannot be read); an item whose name was found in several scenes has no "
                 "version list — you choose the scene and it opens at the current version.",
                 "The right-click menu of the video area has the same {{harmony.menu}} ▸ at the very top — it opens the scene of the "
                 "file shown as A (disabled when no video is open).",
                 "Items from a show list (inside `…/<job>/scene-<scene>/frames/`) open straight away, from the path alone.",
                 "Items brought in with {{sidebar.open_folder}} or by drag and drop are looked up in the Harmony database by file name. The "
                 "search starts in the background 1 second after the list appears; it reads with one thread while you are playing, "
                 "dragging the slider, opening a video or while thumbnails are being made, and with four threads when idle.",
                 "A video opened from Finder or File Explorer (double-click or Open With) and the list of [[library/local|that PC's "
                 "own shows]] are not looked up by name (`not a Harmony scene` — open its folder with {{sidebar.open_folder}} to look "
                 "it up).",
                 "If the same render name exists in several scenes, you choose from an `environment / job / scene` list after "
                 "clicking. Cancel and nothing opens.",
                 "The {H} key (ㅗ on a Korean keyboard) opens the scene of the one item selected in the sidebar list (pressed in the list) or of the video shown (pressed in the video area, like the right-click menu) at "
                 "{{harmony.current_version}} with the Harmony you last opened from the menu (remembered on this PC — at first the "
                 "highest version; its line in the menu ends with `(H)`), and if it cannot open, a small window shows the same text "
                 "as the menu's disabled line.",
                 "What the disabled lines mean — `Harmony is not installed` (the places looked in are in the tooltip), `select only "
                 "one`, `not a Harmony scene` (a show-list item that is not inside `scene-*/frames`, or an item that is not looked up by "
                 "name), `finding the scene…`, `no Harmony scene found`.",
                 "The Harmony database must be connected (mounted) on this PC. The start, end and failure of a search are written to "
                 "the app log as lines starting with `[하모니]`; a failure to open is shown in an error window.",
                 "On a Mac, macOS asks you the first time to allow Local Network access — it must be allowed for the scene to open (the "
                 "first attempt may fail; if you did not allow it, turn YesonCheck (listed as YesonCheck_Autocut_…) on in System Settings → Privacy & Security → Local Network).",
             )),
         )),
    Page("library", "Shows · folders · bookmarks", "Lists & files",
         "Three ways to load the videos to review — choosing from a show, opening a folder, and bookmarks.",
         (
             ("h", "Show → season → job", "works"),
             ("note", "Choosing **show → season → job** is a feature specific to Yeson's in-house workflow — it is tailored to "
                      "Yeson's show folder structure and shared settings. On a PC outside the company, register "
                      "[[library/local|that PC's own shows]] and choose them in the same place; open any other folder "
                      "with [[library/folder|Opening a folder]] or [[library/bookmarks|Bookmarks]] below."),
             ("list", (
                 "In the {{sidebar.works}} group at the top of the sidebar, choose **show → season → job** in that order; the "
                 "videos of that job come into the list. This group is shown only on PCs that have loaded the shows at least once. "
                 "→ [[sidebar]]",
                 "Until you choose a season, the job box only shows {{picker.job}}. For a show without seasons, go straight from show → job.",
                 "The show list is read from the shared settings. If a show is not shown or its folder cannot be found, tell your "
                 "administrator — shows are added and paths are corrected in {{menu.tools}} → {{menu.tools.work_paths}} (password "
                 "required).",
                 "On Windows, if the shared settings folder is somewhere else, choose it with Settings → {{settings.shared_config}}.",
                 "If the shared settings cannot be found (not connected to the in-house NAS, or outside the company), the app starts "
                 "without any notice window and the in-house show list is empty. "
                 "In-house, check the NAS connection and start the app again (on Windows, if it still is not found, "
                 "choose the folder yourself with Settings → {{settings.shared_config}} above). The reason is behind the "
                 "{{local_works.reason}} button of the window that "
                 "{{menu.tools}} → {{menu.tools.work_paths}} opens. If the shared settings folder opens but the file in it is broken or "
                 "missing, a ‘공유 설정 오류’ (Shared settings error) window tells you at startup.",
             )),
             ("h", "Shows on a PC outside the company", "local"),
             ("list", (
                 "On a PC that cannot find the in-house shared settings, {{menu.tools}} → {{menu.tools.work_paths}} opens **a show list "
                 "saved only on that PC** (no password). Register a show name and a folder on that PC with {{local_works.add}}, and it "
                 "appears in the {{sidebar.works}} group of the sidebar. This window follows the screen language.",
                 "For each show you set **how many more folders to choose** — one of {{local_works.level.0}}, {{local_works.level.1}} "
                 "and {{local_works.level.2}}. The second and third boxes show {{picker.folder}}, and what you choose there are the "
                 "subfolders of that folder.",
                 "The videos and image sequences under the last folder you chose are listed, **including all its subfolders** — the same "
                 "rule as [[library/folder|Opening a folder]], so any folder structure works.",
                 "If the folder has moved, correct it with {{local_works.folder}} in the same window, and the number of steps with "
                 "{{local_works.levels}}. {{local_works.remove}} only removes it from the list — the folder and its videos stay. "
                 "Choosing the same folder again only re-reads the list (the video you are watching stays).",
                 "This list is not used on a PC that has read the in-house shared settings — in-house, the show list on the NAS is used as before.",
             )),
             ("h", "Opening a folder", "folder"),
             ("list", (
                 "Choose a folder with {{sidebar.open_folder}} in the sidebar ({I} — also in the {{menu.file}} menu), or drop a "
                 "folder onto the window.",
                 "The videos in that folder go into the Mov tab and the image sequences into the Seq tab. If the folder contains "
                 "only sequences, the sidebar switches straight to the Seq tab.",
                 "If you choose a **file** instead of a folder in {{sidebar.open_folder}}, only that file is brought in, not its whole "
                 "folder — as when you drop a file onto the window, it opens in A and is added to the Mov list (a frame of an image "
                 "sequence opens that sequence). On a Mac you choose a folder, or one or more files, in the same dialog. On Windows the button "
                 "shows {{sidebar.open_folder.folder}} and {{sidebar.open_folder.files}} to choose from, and the {I} key and the "
                 "{{menu.file}} menu open the folder dialog.",
             )),
             ("h", "Bookmarks", "bookmarks"),
             ("fig", "bookmarks", "Bookmark manager window", ()),
             ("p", "Keep the folders you open often as bookmarks and open them directly. Bookmarks are saved separately for each "
                   "user of this PC."),
             ("list", (
                 "**Adding** — choose a folder with {{sidebar.bookmarks}} ▾ → {{sidebar.bookmark.add}} in the sidebar; a folder "
                 "dropped onto the window is also added automatically.",
                 "**Opening** — open the manager window with {{sidebar.bookmarks}} ▾ → {{sidebar.bookmark.manage}}, then "
                 "double-click an item ({Enter} or the window's ‘폴더 열기’ (Open folder) button does the same).",
                 "**Editing a path** — click the selected item once more, or right-click → **경로 수정** (Edit path), to edit it in "
                 "place. Finishing with {Enter} saves it immediately; {Esc} cancels. You can also copy a path in another app and "
                 "paste it.",
                 "**Right-click menu** — ‘경로 복사’ (Copy path) · ‘경로 수정’ (Edit path) · ‘폴더 열기’ (Open folder) · "
                 "‘삭제’ (Delete).",
                 "If you change a path to a folder that does not exist right now, it is saved but a warning appears; if you "
                 "change it to a path that is already in the bookmarks, the edit is reverted.",
             )),
         )),
    Page("sequences", "Image sequences", "Lists & files",
         "Open the numbered images of a render folder (`name-0001.tga`, `name-0002.tga` …) like a video, to play and compare them.",
         (
             ("fig", "seq_tab", "A sequence opened from the Seq tab", (
                 "**Seq tab** — the list of sequences.",
                 "**Sequence list** — one row per sequence (name and frame range). Move with {↑} {↓} to open that sequence.",
                 "**Count line** — the number of sequences.",
                 "**File name** — a sequence is shown as `name.seq`.",
             )),
             ("h", "Files treated as a sequence", "names"),
             ("list", (
                 "A set of two or more files named in the form `<name>-NNNN.<ext>` (same name, extension and number of digits).",
                 "Extensions: tga · png · jpg · jpeg · tif · tiff · exr.",
                 "If the same folder has a matching `<name>.mov` (or, if there is none, `.mp4`), the FPS of that video is used; "
                 "otherwise it is 24 fps.",
                 "For a frame whose number is missing, the frame right before it is shown as is.",
                 "Frames that Toon Boom Harmony writes for its previews (`preview-<hex>-<number>.<ext>`) and, inside a `frames` folder, "
                 "any file starting with `preview-` (a frame or a video) are not review material and are left out of the list. They "
                 "still open if you choose such a file yourself or drop it onto the window.",
             )),
             ("h", "Opening", "open"),
             ("list", (
                 "When you open a folder that contains sequences ([[library/folder|Opening a folder]]), they are listed in the "
                 "Seq tab.",
                 "If you choose a single frame file with {{menu.file}} → {{menu.file.open_a}} or {{menu.file.open_b}}, or drop it "
                 "onto the video area, the **whole sequence** that the frame belongs to opens from its first frame. Dropping two "
                 "different sequences opens them in A and B.",
                 "An image that stands alone (only one file) is not a sequence, so it opens as a single picture.",
             )),
             ("h", "Playback · annotations · comparison", "use"),
             ("list", (
                 "Playback, frame stepping, the slider and revision annotations work exactly as with videos.",
                 "A/B wipe works only between sequences (for example `_tk1` versus `_tk2`).",
                 "OCR / cut detection, playing the selected videos in a row and the slider preview cannot be used with sequences.",
             )),
             ("h", "Right-click menu", "menu"),
             ("fig", "seq_menu", "The menu shown when you select a sequence and right-click", ()),
             ("table", None, (
                 ("{{side_menu.seq.open_a}} · {{side_menu.seq.open_b}}", "Opens that sequence in A or B."),
                 ("{{side_menu.seq.export}}", "Creates a mov file for each selected sequence (see below)."),
                 ("{{side_menu.seq.thumbnails}}", "Regenerates the thumbnails of the selected sequences."),
                 ("{{side_menu.seq.info}}", "Shows information about that sequence."),
                 ("{{open_with.menu}} ▸",
                  "Passes the first frame file to a registered app. → [[sidebar/openwith|Opening with another app]]"),
                 ("{{harmony.menu}} ▸", "Opens the Harmony scene of the selected sequence. → [[sidebar/harmony|Opening the scene in Harmony]]"),
             )),
             ("h", "Making MOV files from selected sequences", "export"),
             ("steps", (
                 "Select one or more sequences in the Seq list.",
                 "Right-click → {{side_menu.seq.export}}",
                 "Choose the output folder — it must be **a different folder**, not the one that contains the sequences.",
                 "A `<name>.mov` (h264) is created for each sequence. If you cancel in the progress window, the file that was "
                 "being created is deleted.",
             )),
             ("warn", "If a mov with the same name already exists in the output folder, it is overwritten without asking."),
             ("note", "Frames that could not be read (corrupt file, network drop) are filled with the frame right before them to "
                      "keep the length, and the progress window tells you how many frames were filled. Check the source frames "
                      "before delivery."),
         )),
    Page("annotations", "Revision annotations", "Review tools",
         "Leave a “please fix this” note on a specific scene of a video, as drawings and text. Annotations are saved automatically, "
         "and can be exported as a video that includes them.",
         (
             ("fig", "annotation", "Annotation mode on, with an ellipse, text, an arrow and pencil strokes drawn", (
                 "{{annot.mode}} — turns red when it is on. While it is on, you draw on the video.",
                 "**Tool · Color** — Pencil / Text / Rectangle / Ellipse / Line / Arrow; Red · Yellow · Green · Sky blue · White. At first the "
                 "{{annot.tool.pencil}} tool is selected (the picture shows the tool switched to the arrow after writing with the pencil).",
                 "**Text size · Line width · Frames (from ~ to)** — the frames are the range in which the annotation is visible.",
                 "**Annotation list** — select an annotation to go to its start frame; you can then change its display frames, "
                 "size and line width.",
                 "**Annotations on the video** — click one in annotation mode and yellow dots appear (the arrow in the picture); "
                 "drag to move or resize it. With the {{annot.tool.pencil}} tool a click draws a dot and does not select an existing annotation — "
                 "switch to another tool, then click.",
                 "**{{badge.annotation}} badge** — indicates that the mode is on. The cursor also becomes a crosshair.",
             )),
             ("h", "Drawing", "draw"),
             ("steps", (
                 "Open a video in A and click {{transport.annotate}} on the playback bar to open the {{panel.annotation}} panel "
                 "({N} opens the panel you used last, so it may open the OCR panel instead).",
                 "Turn on {{annot.mode}}.",
                 "Choose a **Tool** and a **Color**.",
                 "With the {{annot.tool.pencil}} tool, **put the pen down and draw** on the video and the line stays as drawn. For shapes "
                 "(rectangle, ellipse, line, arrow), **drag** on the video; for text, **click** and type the text in the dialog that appears.",
                 "Set the range in which the annotation is visible with the start and end of **Frames**. If the start and end are "
                 "the same, it is visible on that one frame only.",
             )),
             ("note", "The text input dialog appears only with the {{annot.tool.text}} tool. With a shape tool, clicking without "
                      "dragging draws nothing."),
             ("h", "Pencil", "pencil"),
             ("p", "Write directly on the video like handwriting, with a tablet pen or the mouse. When you choose the {{annot.tool.pencil}} "
                   "tool, a hint appears in the panel."),
             ("list", (
                 "Press **{D}** for {{menu.tools.pencil}} — the tool switches to the {{annot.tool.pencil}} tool and annotation mode turns on; "
                 "press it again in that state and annotation mode turns off (you do not need to open the panel with {{transport.annotate}} "
                 "on the playback bar). **{Esc}** also turns annotation mode off (while a stroke is being drawn, only that stroke is dropped).",
                 "From pen down to pen up is **one stroke**. Strokes written in a row are grouped into **one annotation**, which appears in "
                 "the list as `Pencil … · n strokes`.",
                 "A new annotation starts when you write on another frame, change the color, line width or frames, reach 200 strokes in one "
                 "annotation, turn annotation mode off or change the video, change the tool, or select another annotation in the list.",
                 "**{Ctrl+Z}** (⌘+Z on Mac) undoes the last stroke of the annotation you are writing — it works only while annotation mode "
                 "is on and the tool is the {{annot.tool.pencil}} tool, and only on a frame where that annotation is visible (on other frames it does "
                 "nothing); holding it undoes stroke after stroke.",
                 "Display frames: if the Frames (from ~ to) fields of the panel contain the current frame, the annotation is visible in that "
                 "range; otherwise only on the frame you wrote on. The values in the fields are not changed.",
                 "**Moving · resizing**: switch to another tool (for example the rectangle), then press **on a line** of the pencil annotation and "
                 "drag to move it as a whole — empty space without a line is not picked, so you can still draw a new shape inside the area around "
                 "a pencil annotation. When you pick it or select it in the list, yellow dots appear at the four corners of the box around it; "
                 "dragging a corner resizes it while the opposite corner stays fixed (it never flips). The line width, color and display frames "
                 "stay the same. When a moved or resized annotation is saved, this window's strokes are kept — strokes added to it in another "
                 "window in the meantime are lost. You can also select it in the list and delete it with the {{annot.delete}} button, or change "
                 "its line width and display frames.",
                 "It is **saved automatically** a moment (about 0.8 seconds) after you stop writing. Nothing is saved while you write; turning "
                 "annotation mode off, changing the video or clicking the {{annot.export}} button saves immediately.",
                 "It is included in the video made with the {{annot.export}} button.",
             )),
             ("note", "The line width is constant — pen pressure is not used yet. During a wipe, the pencil is visible over the B side as well. "
                      "The screen is drawn by Qt and the exported video by another method, so the edges can look slightly different."),
             ("warn", "Versions older than this one draw pencil annotations neither on screen nor in exports — in their list they appear only "
                      "as the word `pencil`, and the data stays in the file. If an older window selects a pencil annotation in the list and changes its "
                      "line width or display frames, strokes added to it in another window after that window read the file can be lost. "
                      "Update every PC that uses the same shared folder."),
             ("h", "Screenshot — copy · drag · save", "screenshot"),
             ("p", "Captures a region of the screen as an image, exactly as it looks, and copies it to the clipboard, drags it into a chat window, or saves it as a file. Take a shot of the spot to fix and paste it "
                   "straight into a chat window. You can pick not only the video area of the app but also another monitor or regions outside the app. "
                   "When pasted or dropped it arrives as a file named `video-name_f<frame number>.jpg` (for example `EP101_SC001_TK1_f0042.jpg`), so you can tell "
                   "which scene it is at a glance. That name is used only while the centre of the frame is over the video picture; if you moved the frame to another monitor or over another app, the window is minimised, or no video is open, the file is named `YesonCheck_<date>_<time>.jpg`. Programs that only accept images get the image. "
                   "The files used for copying and dragging are kept briefly in a user folder on this PC, and files older than 7 days are removed automatically — saved files are never removed."),
             ("list", (
                 "**Three ways to start** — press **{S}** (the same key on a Korean keyboard layout), the {{transport.screenshot}} button on the "
                 "playback bar just left of {{transport.wipe}} (always available, whatever annotation mode or video you have — icon only in a narrow window), or {{menu.tools}} → {{menu.tools.screenshot}}. "
                 "It is also in the {{menu.tools}} entry of the menu that opens when you right-click the video.",
                 "Each time a **frame** appears. The screen is left as it is — only the frame's border (a white line with a dark line just outside it) and its handles are drawn, so the frame shows on any background, and **outside the frame you can click other windows as usual** (for example, click a chat window to paste). In the tool bar below "
                 "the frame you see the size to capture (in pixels), and hovering a button shows its key.",
                 "Drag inside the frame to **move** it, drag a handle on an edge or corner to **resize** it. You can also drag the frame **onto another monitor** — the monitor that holds the centre of the moved frame becomes the frame's monitor, and the frame shrinks to fit if it is bigger than that monitor. "
                 "The frame never straddles two monitors — it always stays inside one, and resizing stays inside that monitor too. There is no longer a way to drag outside the frame to pick a different area — a click outside the frame goes to the window below.",
                 "**{Enter}** or **{S}** (the same key on a Korean keyboard layout) copies (with the Move tool a double-click inside the frame copies too), **{Ctrl+S}** (⌘+S on Mac) saves, "
                 "**{Esc}** closes the frame (while you are drawing a mark it only drops that stroke — the {{shot.cancel}} button on the tool bar always closes), "
                 "a right click inside the frame opens the correction phrase menu (see 'Marking inside the frame' below), and **{R}** (or the {{shot.reset}} button on the tool bar) puts the frame back at its first position. "
                 "Connecting or disconnecting a monitor closes the frame.",
                 "**The frame stays after you copy** — it stays open until you close it with {Esc} or the {{shot.cancel}} button, so you can fix the marks or move the frame and copy, drag or save again. "
                 "At the moment of capture the frame briefly disappears and comes back (on Mac a region inside the app window is drawn by the app itself, so the frame stays). Either way the frame is never in the image.",
                 "At first the frame fits the picture shown on screen exactly (the video area if you zoomed in so the picture goes past it, or if there is no video); it opens there every time — a position or size you set in an earlier frame is forgotten once that frame is closed.",
                 "The captured image (copy, drag and save alike) is exactly what you see, in **device pixels** (twice the size on a 2x screen). "
                 "Paste it in a chat window with **{Ctrl+V}** (⌘+V on Mac).",
                 "When it is copied, `Screenshot copied (width×height)` appears next to the tool bar for 1.5 seconds (the tool bar buttons do not move while it shows). Playback does not stop unless you start a mark.",
                 "**Drag** — **hold down** the drag button on the tool bar (six dots — hovering it shows {{shot.drag}}) and drag it into a chat window. "
                 "The capture is taken the moment you press the button, and the drag starts only if the button is still held after the capture — let go before that and nothing is dragged; {{shot.drag.released}} shows next to the tool bar for 1.5 seconds. "
                 "While you drag the frame is hidden, and it shows again when you drop. "
                 "What you drag is a named JPG (quality 95) file — on Windows it always arrives as a file; on Mac the same image as a copy is dragged along with it, so depending on the receiving program it arrives as a file or as an image. "
                 "Dropping on the YesonCheck window you dragged from (the video area or the lists) does nothing. Dragging does not change the clipboard.",
                 "**Save** — the save button on the tool bar (a down arrow over a base line) or **{Ctrl+S}** (⌘+S on Mac) saves the captured image as a JPG (quality 95) in the save folder. "
                 "The name is the same as for a copy (`video-name_f<frame number>.jpg` when the centre of the frame is over the video picture, otherwise `YesonCheck_<date>_<time>.jpg`), and if a file with that name already exists it is not overwritten — `_2`, `_3`… is added. "
                 "Once saved, `Saved: <file name>` shows next to the tool bar for 3 seconds and the frame stays. Saving does not change the clipboard. Hover the save button to see the current save folder.",
                 "**Save folder** — by default `Downloads\\yesoncheck_screenshot` on Windows and `Pictures/yesoncheck_screenshot` on Mac, created on the first save. "
                 "Open it, change it or go back to the default folder in Settings → {{settings.shot_folder}} (saved on this PC only — [[settings]]). "
                 "If the chosen folder has gone or cannot be written to, nothing is saved anywhere else and an error window says why. "
                 "On Mac, if you choose a folder such as Downloads or Desktop, macOS may ask on the first save whether to allow access — if you don't allow it the image cannot be saved, "
                 "so allow YesonCheck in System Settings → Privacy & Security → Files & Folders, or choose another folder.",
                 "**The frame and marks stay until you close them with {Esc}** — when you bring another app to the front, its windows cover the frame, and the frame shows again when you come back to YesonCheck. Only the part under the frame, the tool bar and the little handle squares that stick out beyond the frame cannot be clicked in the window below (the frame takes those clicks). "
                 "Keys ({Esc}, {Enter}, {Ctrl+S} (⌘+S on Mac)) go to whichever window is active, so after using another window **click the frame once** before using them — with a drawing tool selected (pencil, eraser, shapes) that first click only wakes the frame and draws or erases nothing, so click once more to start drawing (the move tool and the handles work on the first click). Pressing {S} in the player window also makes the frame active again. {Esc} also closes the frame in one press while the player window has the keyboard (after dragging its title bar or clicking the player) — in a text field, {Esc} belongs to that field. "
                 "**A frame that sits over the video picture follows the video** — when you move or resize the player window, go full screen, or zoom or pan the video, the frame and the marks you drew move, grow or shrink together with the picture (line widths and text sizes stay the same). On Mac a frame over the video picture is attached to the player window and on Windows it is drawn inside the player window, so **it moves along while you drag the window**. "
                 "On Windows, if the centre of the frame is outside the video picture, the frame reaches outside the player window or it is on another monitor, it is drawn in a separate window as before, "
                 "and while it is drawn inside the player window, other windows of this app floating over the player window cover it (to always use a separate window, see `YESONCHECK_SHOT_HOST=overlay` in [[trouble/env]]). "
                 "If the centre of the frame is outside the video picture (on another monitor or over another app) it stays where it is. When you move the frame yourself or change a mark, the frame is re-anchored at that spot. "
                 "When an error window or question window of this app opens, the frame hides for a moment so it does not cover that window, and comes back by itself with the same position and marks once that window is closed. "
                 "If a capture or save failed and an error window opened, or the screen recording notice appeared, the frame stays hidden — "
                 "press {S} (or the {{transport.screenshot}} button on the playback bar) to bring it back with the same position and marks.",
                 "The file name and frame number are not added to the image separately — turn on the B text in {{menu.view}} and they are visible, so they are captured too.",
             )),
             ("note", "On Mac, a region **inside** the app window (below the title bar) is drawn by the app itself, so it needs no permission and shows no macOS prompt — "
                      "another app's window lying over the app window is not included. To capture a region that reaches **outside** the app window (other apps, the desktop), "
                      "turn on YesonCheck in System Settings → Privacy & Security → Screen Recording (named 'Screen & System Audio Recording' from macOS 15). "
                      "Without that permission nothing is captured (copy, drag and save alike), the frame is hidden and a notice tells you where to turn it on — press {S} to bring the frame back. If macOS does 'Quit & Reopen' when you turn it on, "
                      "every open YesonCheck window closes, and even afterwards macOS asks again from time to time whether to keep allowing it (a macOS rule the app cannot turn off)."),
             ("h", "Marking inside the frame", "screenshot_marks"),
             ("p", "While the frame is up, use the **tool bar** below it to draw marks such as circles and arrows right away, then copy, drag or save. "
                   "The marks go **only into the captured image** and are not saved as annotations on the shot — to keep them on the video so other PCs see them, use annotation mode (pencil)."),
             ("list", (
                 "The **tool bar** sits right below the frame, lined up with its left edge (above it if there is no room below, inside the bottom of the frame if neither fits). From the left it has seven tools — "
                 "{{shot.tool.move}}·{{shot.tool.pencil}}·{{shot.tool.rect}}·{{shot.tool.ellipse}}·{{shot.tool.line}}·{{shot.tool.arrow}}·{{shot.tool.eraser}} — "
                 "of which exactly one is pressed, then five colors (red, yellow, green, sky blue, white), three widths (2·4·8), "
                 "the {{shot.undo}}, {{shot.delete}}, {{shot.reset}}, drag, save, {{shot.copy}} and {{shot.cancel}} buttons, and the size to capture at the far right. The key in parentheses next to a tool name also switches to that tool. "
                 "When the frame is narrow, the tool bar wraps between its groups (tools, colors, widths, buttons, size) first, into several rows (at most three) — if even three rows do not fit the frame's width, the tool bar is wider than the frame.",
                 "The first tool is Move — the frame behaves exactly as before. Pick another tool and **drag inside the frame** to draw. The handles on edges and corners still resize.",
                 "The pencil follows your drag as a free curve (a tap makes a dot), a rectangle or ellipse uses the two dragged points as opposite corners, and a line or arrow runs from start to end (the arrowhead grows with the width, and on a short line it is at most half the line's length). "
                 "A shape dragged less than 3 pixels is not created. The width goes into the image exactly as you saw it (on a 2x screen it is twice as many pixels in the image), and pen pressure is not used.",
                 "**Moving and resizing** — with any tool other than the pencil and the eraser (Move, rectangle, ellipse, line, arrow), press on the **line** of a drawn mark to select it, and drag to move it as a whole (no new shape is drawn and the frame does not move). "
                 "A selected mark shows white **handles** — the four corners for a rectangle, ellipse or pencil stroke, the two ends for a line or arrow — and dragging a handle resizes it (a line or arrow moves that end; a pencil stroke grows or shrinks from the opposite corner and never flips). "
                 "The empty inside of a rectangle or ellipse is not picked up, so you can draw inside it, and pressing anywhere that is not a mark's line releases the selection and draws or moves the frame as before. "
                 "With the pencil tool, pressing on a mark always starts a new stroke. The handles show only on the frame on screen and never go into the copied image (a moved or resized mark goes in with its new shape).",
                 "**Changing color and width** — with a mark selected, press a color button and that mark turns that color, and so does the next mark you draw (text too). "
                 "With a shape or pencil stroke selected, press a width button and that mark takes that width, and so does the next mark you draw — if the selected mark is text, the text stays as it is and only the size of the next text you place changes (resize text with its corner handles). "
                 "Pressing the button that is already pressed also applies to the selected mark, and each change is one undo step (undo brings the old color or width back). "
                 "Selecting a mark alone does not change the tool bar's color or width. The copied image gets the new color and width.",
                 "**Deleting** — delete the selected mark with the {{shot.delete}} button ({Backspace} works too). That button is enabled only while a mark is selected. "
                 "Drag inside the frame with the {{shot.tool.eraser}} tool and **only the parts the eraser (circle) passes over** are erased; what is left becomes separate marks, piece by piece (same color and width). "
                 "Pencil strokes and shapes work the same, so the pieces of a cut rectangle, ellipse, line or arrow are pencil line pieces from then on (each piece can be selected and moved). There is nothing to erase in the empty inside of a rectangle or ellipse. "
                 "The eraser size follows the width buttons (thinner is smaller), and with the eraser tool a circle of that size follows the pointer inside the frame — the circle shows only on screen and never goes into the copied image. "
                 "To delete a whole mark, select it and use the {{shot.delete}} button. The eraser does not select or move marks, and it is not remembered for the next screenshot (that one opens with the tool you used just before the eraser in that frame).",
                 "**Undo** is the {{shot.undo}} button, one step at a time — a drawn mark is removed, a moved or resized mark goes back to its earlier shape, a mark whose color or width changed to its old color or width, and a deleted mark comes back in its place (everything one eraser drag erased comes back together — a cut shape comes back as a shape). "
                 "While you are drawing it drops only that stroke, and while you are dragging a mark or the eraser only that drag (what the eraser deleted comes back). The shortcut is {Ctrl+Z} (⌘+Z on Mac). "
                 "{Esc} drops only the current stroke or mark or eraser drag while there is one, otherwise it closes everything together with the marks.",
                 "**Correction phrases** — **right-click** inside the frame (a tablet pen's side button) to open the correction phrase menu: `컬러팝업` · `레그수정` · `DX처리` · `효과빠짐` · `톤 빠짐` · `하이라이트 빠짐` · `그림자 빠짐` · `이지인아웃추가` · `카메라팬수정` · `멀티팬` · `바이팩` · `렌더링에러`, and {{shot.phrase.custom}} at the bottom. "
                 "Pick a phrase and that text goes right next to the spot you right-clicked (pushed back inside if it would run past the frame). {{shot.phrase.custom}} opens a one-line input box and puts in what you type (empty or cancelled puts in nothing). "
                 "The text color is the color button when the menu opened (after placing, select it and press a color button) and the **size when placed is the width button** (2·4·8 → 16·22·32 pixels, bold), with a dark outline so it reads on both light and dark pictures. "
                 "Placed text is a mark like the others — one undo step, goes into the copied image, stays put when the frame moves — and pressing it with any tool other than the pencil selects it so you can drag it (selected text gets a white box around it and white handles on its four corners, neither of which is in the image). "
                 "**After placing it**, select the text and drag a corner handle to resize it — the opposite corner stays put and the text keeps its shape (width to height) as it grows or shrinks (down to 10 pixels high at the smallest, it does not flip when you drag past the opposite corner, and the dark outline keeps its width at any size), and it is one undo step. "
                 "The width buttons only set the size of the next text you place and do not change text already placed. "
                 "Delete it with the {{shot.delete}} button; the eraser deletes text whole when it touches it. "
                 "A right click is not undo and does not close the frame — if you are drawing or dragging a mark, the eraser or the frame, only that is dropped and no menu opens, and outside the frame the click goes to the window below. The phrase list cannot be edited in the app.",
                 "With a drawing tool or the eraser, a double-click inside the frame does not copy (a pencil draws dots; a rectangle, ellipse, line or arrow is under 3 pixels, so nothing is created). Copy with {S} or the {{shot.copy}} button.",
                 "Marks stick to **that spot on the screen** — move or resize the frame and they stay where they are, and the parts outside the frame are neither shown nor put into the image (they show again when the frame returns). "
                 "Marks show only on the monitor where you drew them; if you move the frame to another monitor, the first monitor's marks are hidden. {R} puts back only the frame and leaves the marks as they are.",
                 "Starting a mark with a drawing tool **pauses** a video that is playing (if the picture moved, the marks would drift off it). While you use only the Move tool or the eraser, playback is left alone.",
                 "The last tool, color and width are remembered while the window stays open, whether you captured or closed (not saved to disk) — from the second time on, press {S} and draw straight away. The marks themselves are not remembered, so the next frame opens empty.",
                 "When you copy, drag or save, the marks are drawn onto the captured image. With no marks at all the image is exactly as captured. "
                 "The marks stay in the frame after the capture, so you can fix them and capture again.",
             )),
             ("note", "The tool bar has no text tool — put short correction phrases in with a right click and write longer explanations in the chat. Text is one line only. There is no redo of an undone step. The tool bar covers the bottom left of the region, so when the frame fills the screen you cannot draw on that spot."),
             ("h", "Editing · deleting · exporting", "edit"),
             ("fig", "annotation_export", "The bottom of the annotation panel", (
                 "{{annot.delete}} — deletes the one annotation selected in the list. {{annot.clear_frame}} — deletes all the "
                 "annotations currently visible on screen at once.",
                 "{{annot.export_dir.choose}} — the folder where the exported video is put.",
                 "{{annot.export}} — creates a new video file with the annotations drawn on it.",
             )),
             ("list", (
                 "If the window is short, scroll down inside the panel to reach the delete and export buttons.",
                 "Closing the panel keeps annotation mode on — the badge at the top right of the video tells you so.",
                 "With annotation mode on, **click** an annotation you have drawn and yellow dots appear. Drag to move or resize it "
                 "(with the {{annot.tool.pencil}} tool a click draws a dot — switch to another tool first).",
                 "Click {{annot.export}}, set the file name, then choose the quality — 균형 (권장) (balanced, recommended) · "
                 "고속 (fast) · 고품질 (high quality) — and **오디오 포함** (Include audio).",
             )),
             ("h", "Saving", "save"),
             ("list", (
                 "Annotations are **saved automatically** — they are kept as a file in the `.yesoncheck` folder next to the video.",
                 "When you open the same video again, its annotations are loaded automatically. The same is true when you open it "
                 "on another PC (same shared folder).",
                 "Editing the annotations of the same video from several windows or several PCs does not erase each other's work "
                 "— provided that every PC runs the latest version.",
                 "Annotations of image sequences are saved in the same folder as well.",
             )),
             ("warn", "{{ocr.roi.select}} and {{annot.mode}} cannot be on at the same time — turning one on turns the other off "
                      "automatically."),
         )),
    Page("ocr", "OCR · cut detection (splitting animatics)", "Review tools",
         "Reads the slate text of an animatic (scene and panel numbers) or detects cuts to divide the video into segments, and "
         "exports each segment as a clip.",
         (
             ("fig", "ocr", "An ROI set in the OCR panel", (
                 "{{ocr.roi.select}} — click it, then drag over the place in the video where the text is.",
                 "{{ocr.roi.clear}} · {{ocr.roi.tracking}} — clears the ROI / makes the ROI follow the text when it moves.",
                 "**OCR method** — choose from the table below.",
                 "{{ocr.analyze}} · {{ocr.analyze_range}} — analyzes the whole video / analyzes only the frame range you specify and "
                 "merges it into the earlier result.",
                 "{{ocr.reopen}} · {{ocr.save}} · {{ocr.load}} — reopens the review window / saves the result to a file / loads a "
                 "saved result.",
                 "**ROI** — the area you set.",
             )),
             ("h", "Analysis methods", "modes"),
             ("table", ("Method", "Use"), (
                 ("Titmouse", "Default OCR settings."),
                 ("King", "Settings tuned for recognizing red text."),
                 ("Bento", "Settings tuned for small text and special formats (for example `Seq 02A_S09 - Panel 6`)."),
                 ("{{ocr.mode.all}}", "You write the pattern of the text to read yourself — `#` is a letter, `W` is a digit. "
                                      "Example: `AB101_C010` → `##WWW_#WWW`"),
                 ("{{ocr.mode.animatic}}", "Detects **cuts (where the scene changes)** instead of text. No ROI is needed."),
                 ("{{ocr.mode.animatic2}}", "Detects cuts with deep learning — including slow transitions such as dissolves and "
                                            "fades. No ROI is needed. On PCs that do not support it, it does not appear in the list."),
             )),
             ("h", "Steps", "steps"),
             ("steps", (
                 "Open an animatic in A.",
                 "Click {{transport.ocr}} on the playback bar to open the {{panel.ocr}} panel.",
                 "(For the OCR methods) Click {{ocr.roi.select}} and drag over the slate text.",
                 "Choose a method and click {{ocr.analyze}}. A progress window appears, and you can cancel.",
                 "When the analysis finishes, the review window opens. Check the segments and correct them.",
                 "Create a clip for each segment with **전체 내보내기** (Export all) or **선택한 항목만 내보내기** (Export selected only).",
             )),
             ("h", "Review window", "review"),
             ("fig", "review", "OCR review window", (
                 "**씬 리스트** (Scene list) — the list of segments found and the details of the selected segment.",
                 "**프리뷰 영상** (Preview video) — plays the selected segment ({Space} to play/pause, {←} {→} to go one frame at "
                 "a time).",
                 "**타임라인** (Timeline) — a strip showing the segments laid out in order. Change the thumbnail size with the "
                 "slider below it.",
                 "**Table** — for each segment, the picture of the text (ROI 샘플 — ROI sample), the text that was read, the "
                 "corrected text (‘편집 텍스트’ — edited text), and the start and end frames. You can edit the cells directly.",
                 "**Editing buttons** — merge · delete · split · rename · undo.",
                 "**Export** — only the selected segments, or all of them, as clips.",
             )),
             ("table", ("Button", "What it does"), (
                 ("선택한 구간 병합 (Merge selected segments)",
                  "Merges the selected segments into one ({D}). Segments that are not adjacent can be merged too."),
                 ("스마트 병합 (Smart merge)",
                  "Automatically merges adjacent segments that have the same Scene number. When you click it, you first choose "
                  "the mode: Standard (기본) / SCENE (확장) (기본 = default, 확장 = extended)."),
                 ("선택 구간 삭제 (Delete selected segments)", "Deletes the selected segments ({X})."),
                 ("씬 분할 (Split scene)", "Splits the selected segment in two at the frame you specify."),
                 ("일괄 리네임 (Batch rename)", "Changes the ‘편집 텍스트’ (edited text) in bulk by a rule (for example, removing ` - Panel A`)."),
                 ("↶ 실행 취소 (Undo) · ↷ 다시 실행 (Redo)", "Undoes or redoes the edit you just made (merge, delete, split, rename)."),
                 ("웹분석 (Web analysis)", "Turns the result into a web page (a report) and opens it in the browser. Edits made in "
                                        "the review window are reflected in the report right away."),
                 ("재분석 (Re-analyze)", "Closes the review window and returns to the main window — for analyzing again with a "
                                       "different ROI or mode."),
                 ("선택한 항목만 내보내기 (Export selected only) · 전체 내보내기 (Export all)",
                  "Creates a clip file for each segment ({R} for all). You choose the folder to save to."),
             )),
             ("list", (
                 "**사운드 포함** (Include sound) — when checked, the clips include sound.",
                 "**내보내기 모드** (Export mode) — 균형 (빠르고 정확) (balanced: fast and accurate) · 고속 (fast) · 고품질 (최고 화질) "
                 "(high quality: best picture). In 고속 mode you choose the bitrate.",
                 "The length of a segment is shown as a number of frames.",
             )),
             ("warn", "The analysis result is lost when you open a video in A (even if you open the same video again), and also "
                      "when you close the app. To keep it, save it to a file with {{ocr.save}} in the OCR panel and load it later "
                      "with {{ocr.load}}. If you only closed the review window, you can reopen it with {{ocr.reopen}}."),
             ("note", "OCR and cut detection cannot be used with image sequences."),
         )),
    Page("settings", "Settings (Settings menu)", "Settings & management",
         "The items under Settings in the menu bar. The items shown differ slightly between Mac and Windows.",
         (
             ("fig", "settings_menu", "Settings menu (Mac)", ()),
             ("table", ("Item", "What it does"), (
                 ("{{settings.decoder}}",
                  "The submenu with two Mac playback settings ({{settings.decoder.fast_seek}} · {{settings.decoder.h264_cache}}). "
                  "There is no decoder choice — on a Mac, ProRes that is not HDR opens with the Mac decoder (VideoToolbox). Mac only. → [[prores]]"),
                 ("{{settings.decoder}} → {{settings.decoder.fast_seek}}",
                  "Makes dragging the slider and long jumps quick, like QuickTime Player — always the exact frame. On by default. "
                  "The choice is applied to this window right away. Mac only. → [[prores/seek]]"),
                 ("{{settings.decoder}} → {{settings.decoder.h264_cache}}",
                  "While you are idle, loads the frames of 4K H.264 into memory so dragging anywhere is instant — "
                  "{{settings.decoder.h264_cache.off}} / 10%–50% (a share of that Mac's physical memory, 20% by default, off by default on Apple Silicon Macs). The GB and "
                  "‘4K about n s’ in each item are worked out from that Mac's memory. The choice is applied to this window right away. "
                  "macOS cannot give this memory to other apps. Mac only. → [[prores/h264mem]]"),
                 ("{{settings.qt_color}}",
                  "Draws with the colors QuickTime Player shows (file color tag → monitor). On by default — when it is off, the picture "
                  "is drawn without conversion as before. The choice is applied to this window right away. ProRes and H.264 opened "
                  "with the Mac decoder change; image sequences stay as they are. Mac only. → [[prores/color]]"),
                 ("{{settings.display}}",
                  "How the picture is drawn — {{settings.display.cpu}} / {{settings.display.gpu}}. If 4K playback stutters, try "
                  "GPU. It applies from the next window you open, and the `This window:` line in the menu shows the method actually "
                  "in use. Windows only."),
                 ("{{settings.downscale}}",
                  "The filter used when the video is **scaled down** to fit the window — {{settings.downscale.linear}} / "
                  "{{settings.downscale.area}}. If thin lines look uneven (shimmering) in the scaled-down view, try High quality. "
                  "The choice is applied to this window right away. Every frame is scaled down on the CPU, so if 4K playback "
                  "becomes slow, switch back to Linear. At 1:1 or when the view is enlarged, the two filters are the same. "
                  "Windows only."),
                 ("{{settings.hover_thumbs}}", "Turns the [[playback/hover|slider preview]] on and off (on by default)."),
                 ("{{settings.shot_folder}} ▸", "The folder where [[annotations/screenshot|screenshots]] are saved — the first line is the current folder (`(default)` at the end when it is the default folder), "
                                          "{{settings.shot_folder.open}} (creates the default folder first if it does not exist yet) · {{settings.shot_folder.change}} · "
                                          "{{settings.shot_folder.reset}} (off when it is already the default). The default is `Downloads\\yesoncheck_screenshot` on Windows and `Pictures/yesoncheck_screenshot` on Mac."),
                 ("{{settings.shared_config}}",
                  "Chooses the folder that holds the shared settings such as the show paths. Windows only."),
                 ("언어 (Language)",
                  "Switches the text of the main window between 한국어 / English. The choice is applied to this window right away. "
                  "At first it follows the language of the OS. Secondary windows (OCR review, bookmark manager and so on) and "
                  "error messages are in Korean."),
             )),
             ("note", "Fast seeking, 4K H.264 memory, QuickTime-matching color, display rendering, downscale filter, slider thumbnail, screenshot folder and language settings are saved "
                      "**on this PC only**. Other YesonCheck windows that are already open pick up the change the next time they "
                      "are started — except the screenshot folder, which other windows follow from their next save."),
         )),
    Page("windows", "Multiple windows · default video app", "Settings & management",
         "In YesonCheck, each window is one running copy of the app. You can open several windows and review videos side by side.",
         (
             ("h", "Opening more windows", "new"),
             ("list", (
                 "**Mac** — **double-click** the YesonCheck icon in the Applications folder (응용 프로그램 on a Korean Mac) to launch "
                 "it again, and one empty new window opens. Switching to it with ⌘Tab or by "
                 "clicking a window does not open a new window.",
                 "**Mac** — **clicking the icon in the Dock** does not open a new window; the open window comes to the front. "
                 "If the window was minimized to the Dock, it comes back up. Other windows that are already open stay as they are.",
                 "If you **double-click** a video (.mov, .mp4) in Finder or File Explorer, or open it with **Open With** "
                 "(다음으로 열기; on Windows, **Open with** — 연결 프로그램), a new window opens that video in A and adds it to the Mov "
                 "list. If you open several at once, one window opens for each video.",
                 "While a window is closing (up to about 30 seconds while it finishes its work), a new window may not open — "
                 "open it again after the window has closed completely.",
             )),
             ("h", "Opening videos in YesonCheck by double-click", "default"),
             ("fig", "help_menu", "Help menu (Mac)", ()),
             ("table", None, (
                 ("Mac", "The first time you start a new version, the app asks once: “동영상(.mov·.mp4)을 더블클릭하면 YesonCheck로 "
                         "열까요?” — in English, “Open videos (.mov, .mp4) in YesonCheck when you double-click them?” To change "
                         "this later, choose Help → {{help.default_app}}."),
                 ("Windows", "Right-click a video → in **Open with** (연결 프로그램), choose **Yeson Checker** and click **Always** "
                             "(항상) — once each for .mov and .mp4. Help → {{help.default_apps_settings}} opens the default apps "
                             "settings screen of Windows."),
             )),
             ("note", "On Mac, the default app cannot be set from an app opened directly from the disk image (dmg). Move the app "
                      "to the Applications folder and open it from there."),
             ("h", "Help menu", "help"),
             ("table", None, (
                 ("{{help.manual}}", "Opens this manual ({F1})."),
                 ("{{help.update_check}}", "Checks right away whether there is a new version. → [[update]]"),
                 ("{{help.default_app}} / {{help.default_apps_settings}}", "The default app setting described above (Mac / Windows)."),
                 ("{{help.about}}", "Shows the current version."),
             )),
         )),
    Page("update", "Updating", "Settings & management",
         "When a new version is released, the app tells you; when you click, it downloads and installs the update and then "
         "starts again.",
         (
             ("fig", "update_banner", "New-version notification banner", ()),
             ("h", "How to update", "do"),
             ("steps", (
                 "When there is a new version, a notification banner appears at the top of the window. The app checks when it "
                 "starts and every 3 hours while it is running; you can also check right away with Help → {{help.update_check}}.",
                 "Click {{update.notes}} to see what has changed.",
                 "Click {{update.update}} and it proceeds in this order: download → the app closes → install → the app starts "
                 "again. Click {{update.later}} to close the banner; that version is not announced again until you restart the app.",
             )),
             ("list", (
                 "Nothing changes until you click. If the update fails, the current version starts as it is and tells you the reason.",
                 "PCs without internet access get the update from the shared folder.",
                 "You can see the current version in the window title and in Help → {{help.about}}.",
             )),
             ("h", "Updating while several windows are open", "many"),
             ("list", (
                 "When you click {{update.update}}, the app tells you how many other YesonCheck windows there are and asks once. "
                 "Click ‘모두 닫고 업데이트’ (Close all and update): the other windows close normally, and "
                 "only the window where you clicked starts again in the new version.",
                 "Windows that are **busy with a job** such as OCR analysis or export, and windows with **unsaved OCR results**, "
                 "are shown in the confirmation dialog. If you continue, those jobs are stopped and the unsaved results are lost "
                 "— to keep them, cancel and save first.",
                 "If there is a window that does not close, the update is stopped. Close that window and click again.",
                 "If another user account on the same computer has YesonCheck running, the update is not performed.",
                 "If you open YesonCheck while an update is in progress, it only shows ‘업데이트 중입니다’ (Updating) for a "
                 "moment and does not open. Open it again after the update has finished.",
             )),
             ("warn", "**Please update every PC to the new version.** If an old version remains, that PC can erase the annotations "
                      "of other windows and PCs when it saves."),
             ("p", "What changed in each version is on the [[releases]] page."),
         )),
    Page("prores", "ProRes · 4K playback", "Reference",
         "ProRes mov files are opened with a faster method automatically. There is nothing you need to do; this page only lists "
         "things that are good to know.",
         (
             ("h", "How files are opened", "how"),
             ("table", None, (
                 ("Mac", "Opened with the decoder built into the Mac (VideoToolbox) and drawn straight on the GPU — all ProRes "
                         "that is not HDR."),
                 ("Windows", "Opened with the ffmpeg bundled in the app."),
                 ("If drawing fails on a Mac", "Only that window switches to the ffmpeg way by itself and keeps playing (there is no decoder "
                                              "menu). If the window stays blank, close it and open the file in a new window. To watch with the "
                                              "ffmpeg way from the start, start the app with the environment variable `YESONCHECK_MAC_NATIVE=off` — [[trouble/env]]."),
                 ("Other files", "On a Mac, H.264 opens with the Mac decoder while {{settings.qt_color}} is on (the default) — "
                                 "[[prores/color]]. Other formats open exactly as before. Frame numbers are the same with every method."),
             )),
             ("h", "Rewinding and seeking get faster after you pause (ffmpeg method)", "cache"),
             ("list", (
                 "On Windows, and on Mac for videos opened with the ffmpeg method, the whole video is read into memory once you "
                 "stop playing and navigating and stay idle for a moment. After it has all been read, rewinding, {←}, the slider "
                 "and loop playback respond without waiting.",
                 "This uses quite a lot of memory — a 4K video of about 14 seconds (334 frames) takes about 8.3 GB. The memory "
                 "comes back as soon as you close the video or open another one.",
                 "One window uses at most 20% of the PC's memory this way; if the video is larger than that or memory is short, "
                 "only the most recent frames are kept.",
                 "If you open several windows and a 4K video in each, that much more memory is used. If memory is tight, close "
                 "the windows you have finished with.",
             )),
             ("h", "Display color", "color"),
             ("p", "On Windows, and on a Mac with the color setting below turned off, the app draws the values in the file as they "
                   "are, without converting them for the monitor. QuickTime Player "
                   "changes the colors according to the file's color tags and the monitor, so **the picture in the app can look "
                   "different from QuickTime.**"),
             ("p", "On a Mac the app matches QuickTime by default — Settings → {{settings.qt_color}} is **on by default**; when it is "
                   "off, the picture is drawn without conversion as described above. It matches ProRes and H.264 opened with the Mac "
                   "decoder (VideoToolbox); videos opened with the ffmpeg method, HDR, image sequences and other formats keep their "
                   "earlier colors. When one side of the wipe is a video that is not converted (an image sequence, a video opened with "
                   "the ffmpeg method and so on), both sides are drawn without conversion for that time. → [[settings]]"),
             ("list", (
                 "**What changes while it is on (the default)** — the Mac picture looks different from 2.2.1 and from the Windows "
                 "picture. Colors look different on each monitor (as in QuickTime). **H.264 also opens with the Mac decoder** (when "
                 "it is off, H.264 opens the earlier way — frame numbers are the same either way).",
                 "**To turn it off for one run only**, set the environment variable `YESONCHECK_MAC_COLOR=off` (the menu item turns "
                 "grey).",
                 "On an external monitor with HDR turned on in the display settings, it also matches QuickTime (this is about the "
                 "monitor setting, not HDR video. MacBook screens and Apple monitors do not use this HDR-monitor rule).",
                 "**What was checked** — on the two monitors of one Intel Mac used for development (an LG external monitor in HDR "
                 "mode and an ordinary DELL monitor), the screen values matched QuickTime Player within one step (H.264 and ProRes: 32 "
                 "colors each — measured again on the evening of 2026-12-04, after fast seeking was added; frames brought by fast "
                 "seeking have the same colors. For one ProRes color on the DELL the meter's display lagged and the QuickTime side was "
                 "misread in that run; it matched in the run before). **Not measured**: Apple Silicon Macs, MacBook screens and Apple monitors, the LG monitor with "
                 "HDR off, other macOS versions.",
             )),
             ("p", "Changing the setting reopens the H.264 videos already open, on the spot — the frame you were viewing, playback "
                   "and the wipe stay as they were. Files that do not meet the conditions — for example when "
                   "this window switched to the ffmpeg way after a drawing failure, or an H.264 whose frame rate is not constant — open "
                   "the earlier way and are not converted. Only common 8-bit 4:2:0 H.264 files get the matching colors; 10-bit and "
                   "4:2:2 H.264 open the earlier way and their colors do not change."),
             ("p", "Measured on one Intel Mac used for development (one monitor), turning it on did not make the first picture "
                   "appear later. The first time on a Mac, though, the first picture can be about 0.1–0.3 seconds late while the "
                   "app measures a color correction value; after that it uses the saved value (when the first picture is fully drawn, "
                   "real work files and other Macs have not been measured)."),
             ("h", "Fast seeking — dragging the slider (Mac)", "seek"),
             ("p", "For moves that are **not in order** — dragging the slider or jumping far — frames come from the same engine as "
                   "QuickTime Player (AVPlayer), so dragging keeps up like QuickTime Player. It is always **the exact frame**. Playback "
                   "works as before (only the first frame when loop playback goes from the end back to the start comes from fast "
                   "seeking)."),
             ("list", (
                 "**Turning it on and off** — Settings → {{settings.decoder}} → {{settings.decoder.fast_seek}} (on by default, applied "
                 "to this window right away). It is not used once this window has switched to the ffmpeg way after a drawing failure.",
                 "**Where it is used** — ProRes opened with the Mac decoder: every move that skips frames. H.264: for dragging "
                 "backwards; long jumps forward go whichever way was measured faster for that file; short moves forward and one frame "
                 "back ({←}) are left to the Mac decoder reading in order, which is faster there. "
                 "Image sequences have not changed.",
                 "It gets ready in the background after a video opens and its first picture is drawn (median 7.5–11 ms on the "
                 "development Mac — the first one in the app can take longer). Moves before it is ready work as with fast seeking off. "
                 "Opening times showed no noticeable difference with it on or off (same Mac, 3 runs each).",
                 "Frames you pass while dragging are remembered, up to 50 (within 1 GiB — 32 for 4K), so passing them again shows them at once. "
                 "This is cleared when you close or change the video.",
                 "If it cannot be used, the dialog ‘빠른 탐색을 쓰지 못해 이 파일은 예전 방식으로 탐색합니다’ (fast seeking cannot be used, "
                 "so this file is navigated the earlier way) appears once for that file, and that file is navigated the earlier way.",
             )),
             ("table", ("Video · drag", "QuickTime Player", "Earlier method", "Now"), (
                 ("ProRes 4K · backwards at normal speed", "57.6 · 0.035 s", "8.0 · 0.257 s", "55.2 · 0.028 s"),
                 ("ProRes 4K · back and forth quickly", "58.8 · 0.028 s", "25.0 · 0.094 s", "57.2 · 0.035 s"),
                 ("ProRes 1080p · backwards at normal speed", "58.0 · 0.028 s", "22.2 · 0.076 s", "56.4 · 0.028 s"),
                 ("H.264 1080p (GOP 48) · forwards at normal speed", "20.8 · 0.097 s", "7.4 · 0.208 s", "52.4 · 0.035 s"),
                 ("H.264 1080p (GOP 48) · backwards at normal speed", "6.2 · 0.222 s", "8.4 · 0.201 s", "19.6 · 0.212 s"),
                 ("H.264 1080p (GOP 250) · backwards at normal speed", "3.0 · 0.372 s", "5.0 · 0.285 s", "16.0 · 0.219 s"),
             )),
             ("note", "The table shows **picture changes per second · time behind the hand** (measured by dragging with a real mouse "
                      "and capturing the screen 60 times a second; QuickTime Player was measured with the same tool). ‘Earlier "
                      "method’ is fast seeking turned off for ProRes, and {{settings.qt_color}} turned off as in 2.2.1 for H.264. "
                      "Range: one Intel Mac used for development · an ordinary monitor · synthetic videos on a local disk · the "
                      "average of 2–6 runs per cell. Apple Silicon, real files on the NAS and the wipe were not measured. The full table "
                      "is in the README under ‘빠른 탐색’ (fast seeking)."),
             ("warn", "Known limits — for H.264 with a long keyframe interval, quick back-and-forth drags gave mixed results between "
                      "measurements (either way more than 3 times QuickTime Player). Dragging 4K H.264 backwards is still slow (about 5 "
                      "times a second). Repeating ‘drag a little, then stop’ very quickly on a heavy H.264 can still stall for a few hundred "
                      "ms at a time (it did not happen in 32 runs that alternated H.264 with and without fast seeking — the longest wait with "
                      "fast seeking was 0.185 s — and that order was not set up on purpose to measure it). **Not measured**: QuickTime "
                      "Player's values for 4K H.264, dragging image sequences and the wipe with a real mouse, dragging a 4K file where fast "
                      "seeking could not be used (it failed or is not ready yet), and the effect of fast seeking when moving between files "
                      "with {↑} {↓}."),
             ("h", "4K H.264 memory (Mac)", "h264mem"),
             ("p", "In a window where {{settings.qt_color}} is on (the default), **H.264 at least 3840 wide** (4K) opened with the Mac "
                   "decoder is loaded into memory frame by frame while you are idle. Loaded frames show at once wherever you drag the "
                   "slider (backwards too) without being read again. Playback uses the loaded frames when the whole file is loaded; "
                   "when only part of it is loaded, the playback decoder keeps decoding as before while it already stands at that "
                   "frame (so that resuming after a pause does not stall). A thin green line along the top edge of the time slider "
                   "shows which part is in memory now — it grows while filling and, when only part is loaded, moves along with "
                   "playback. It is always **the exact frame**, "
                   "with the same colors. ProRes, H.264 narrower than 3840, image sequences, videos opened with the ffmpeg method or the "
                   "earlier method, and Windows have not changed. (The 4K H.264 dragging values under ‘Known limits’ above were "
                   "measured before this feature.)"),
             ("list", (
                 "**Choosing** — Settings → {{settings.decoder}} → {{settings.decoder.h264_cache}}: {{settings.decoder.h264_cache.off}} "
                 "or 10%–50% (20% by default, off by default on Apple Silicon Macs). The percentage is a share of that Mac's physical memory; the GB in each item is that "
                 "much memory and ‘4K about n s’ is a rough length at 33.2 MB per 4K frame and 24 fps — the numbers differ with the "
                 "Mac's memory (for example, 20% on a 128 GB Mac is 27 GB · about 34 s). The choice is applied to this window right away "
                 "(lowering it releases the farthest frames first, raising it continues filling) and is saved on this Mac only. It is "
                 "not used once this window has switched to the ffmpeg way after a drawing failure, or when {{settings.qt_color}} is off "
                 "(the items in the submenu are grayed out).",
                 "**How much and when** — the whole file if it fits, otherwise only the part around where you are (3/4 behind, 1/4 "
                 "ahead). When A and B are both 4K H.264 they split it in half. Filling happens only after 0.3 seconds without playback "
                 "or dragging, starting right behind where you are. When only a part is loaded, that part follows playback (what you "
                 "just watched stays, frames far behind are released); after dragging far away it is chosen again once you are idle. "
                 "Switching to another file, closing B or closing the window frees it. Opening the same file again (clicking the "
                 "open video in the sidebar again, for example) keeps the loaded frames and fills only what is missing (if the file "
                 "changed after it was opened, or filling stopped for lack of free memory as below, it is filled anew as before). "
                 "It is also freed when the file changes on disk "
                 "after it was opened (re-rendered under the same name) — after that the file is read as it is without this feature, "
                 "so the notice that it was written again after opening appears; opening the file again fills it anew.",
                 "**Memory** — one 4K frame is about 33 MB. macOS cannot give this memory to other apps, so other apps get that much "
                 "less. When free memory drops below 2 GB (2 GiB) filling stops, and while frames are held it is checked every 3 "
                 "seconds (during playback also each time 24 more frames are loaded) and the farthest frames are released if it is "
                 "short. A file stopped this way is not filled again by itself — "
                 "choose the percentage in the menu again or open the file again. The limit is counted per window (several windows "
                 "that each open 4K H.264 use that much more). The percentage counts only the loaded frames — memory used for playback "
                 "(up to about 2 GB for 4K) is separate.",
                 "**Measured values** — on one Intel Mac used for development (128 GB) with 540 frames of synthetic 4K H.264 (keyframes "
                 "75–250 frames apart), running from source with other work running at the same time, driven by commands inside the "
                 "app, once each (switching files twice). Loading all 540 frames (17.9 GB) took 12.7 seconds (from frame 0 — 18.0 "
                 "seconds from frame 250, 26.4 seconds from frame 450). Playback was 23.9–24.0 fps with it on and 23.8 fps with it "
                 "off. Switching to another file after everything is loaded (open → first draw) took 129–140 ms with it on and "
                 "108–112 ms with it off (medians), and the memory came back 1.1–1.6 seconds after switching. Closing the window with frames "
                 "loaded finished in 0.3–1.5 seconds.",
                 "**Dragging speed** — measured by dragging the slider with a real mouse (2026-12-06; the same Mac, one ordinary "
                 "monitor, a 960×540 video area, 540 frames of synthetic 4K, once per motion with other work running at the same "
                 "time; screen updates per second · median time behind the hand). "
                 "With everything loaded, 4K H.264 gave 40.8 updates · 0.056 s dragging backwards at normal "
                 "speed and 48.8 · 0.046 s moving quickly back and forth; 4K ProRes of the same picture on the same day gave "
                 "33.6 · 0.086 s and 41.7 · 0.053 s. With the feature off, 4K H.264 gave 0.8 updates · 1.2 s dragging backwards. "
                 "With only part of the file loaded, dragging inside the loaded part gave 38.4 · 0.056 s, and dragging out of it "
                 "arrives more than 2 seconds late.",
                 "**Known limit** — when only part of the file is loaded and keyframes are far apart (250 frames), moving backwards "
                 "into the loaded part and then playing stalls once for 1.2–2.3 seconds at the end of the loaded part (with it off, "
                 "the same action waits 1.9 seconds to move plus 1.7 seconds to start playing — the total wait is shorter with it "
                 "on). This does not happen when the whole file is loaded. **Not measured yet**: dragging right after opening "
                 "(before filling), dragging back and forth across the edge of the loaded part, comparing the color of a single "
                 "point, real files on the NAS, Apple Silicon and other Macs, a Mac that actually has little memory, real memory "
                 "shortage, measurements in the built app.",
                 "If filling fails, it is only written to the app log (`[H.264 메모리] …`); there is no error dialog. To turn it off "
                 "for one run only, use the environment variable `YESONCHECK_MAC_H264_CACHE=off`.",
             )),
             ("p", "**Fixed** — a file whose video track starts later than its sound (for example a mov whose edit list starts with an "
                   "empty entry) stopped reading at the second frame with an error dialog when opened with the Mac decoder. This is "
                   "fixed (2.2.1 and earlier had it too)."),
             ("h", "Speed", "speed"),
             ("list", (
                 "Use the `real` value in the fps box of the playback bar to see whether playback is running in real time. "
                 "→ [[playback]]",
                 "Playing two 4K videos together with A/B wipe can be slower.",
                 "4K ProRes 4444 has to read about 130 MB per second, so on a 1 Gbps network the first playback may stutter "
                 "(after the file has been read once, it is smooth).",
                 "If 4K stutters on Windows, try Settings → {{settings.display}} → {{settings.display.gpu}}.",
             )),
             ("p", "If a problem occurs, you can go back to the old method in the way described on the [[trouble]] page."),
         )),
    Page("trouble", "Troubleshooting", "Reference",
         "Common symptoms and how to fix them, and where to find the log files to send when you report a problem.",
         (
             ("h", "By symptom", "symptoms"),
             ("table", ("Symptom", "Fix"), (
                 ("No sound on Windows", "Install K-Lite Codec Pack (Basic)."),
                 ("New videos do not appear in the list", "{{sidebar.refresh}} or {F5}."),
                 ("A thumbnail does not match its video", "Select the item and press {R}, or click {{sidebar.refresh}} in "
                                                          "thumbnail mode."),
                 ("B is black in the wipe", "A and B have different sizes (resolutions). Compare videos of the same size."),
                 ("4K playback stutters on Windows", "Settings → {{settings.display}} → {{settings.display.gpu}}."),
                 ("Thin lines shimmer in the scaled-down view on Windows",
                  "Settings → {{settings.downscale}} → {{settings.downscale.area}}."),
                 ("On Mac, the video area is empty or a drawing error dialog appears",
                  "If it is the ‘네이티브 화면 그리기에 실패해 …’ (native drawing failed) dialog, that window switches to the ffmpeg way "
                  "and keeps playing. Only if the video area stays empty, close that window and open the file again in a new window. "
                  "If it happens in every window, start the app with the environment variable `YESONCHECK_MAC_NATIVE=off` below (the "
                  "ffmpeg way, for that run only) or `YESONCHECK_VIDEO_ITEM=pixmap` (draws the picture the old way)."),
                 ("On Mac, the ‘빠른 탐색을 쓰지 못해 …’ (fast seeking cannot be used) dialog keeps appearing",
                  "Turn off Settings → {{settings.decoder}} → {{settings.decoder.fast_seek}}."),
                 ("A slider preview error dialog keeps appearing", "Turn off Settings → {{settings.hover_thumbs}}."),
                 ("While viewing a video, the notice ‘이 영상은 연 뒤에 파일이 다시 쓰였습니다’ (this video's file was written again "
                  "after it was opened) appears",
                  "The video's file was written again after you opened it (usually it was rendered again under the same name). "
                  "When the render has finished, click that video in the list again to open it."),
                 ("ProRes videos do not open on Windows",
                  "This happens when security software blocks the local communication inside the app. Open them the old way "
                  "with the environment variable `YESONCHECK_MOVIE_SOURCE=cv2` described below."),
                 ("The app does not start on Windows after choosing GPU",
                  "Delete the `display_renderer` line in `%LOCALAPPDATA%\\YesonCheck\\prefs.json`, or start the app with the "
                  "environment variable `YESONCHECK_VIEWPORT=raster`."),
                 ("The sidebar has no show chooser, or the show list is empty",
                  "The shared settings were not found. In-house, check the NAS connection and start the app again. Outside the "
                  "company, register that PC's own shows in {{menu.tools}} → {{menu.tools.work_paths}}. "
                  "→ [[library/local|Shows on a PC outside the company]]"),
                 ("A show is not in the list or its folder cannot be found",
                  "Tell your administrator — it is fixed in {{menu.tools}} → {{menu.tools.work_paths}}."),
             )),
             ("h", "App logs (please send them when you report a problem)", "logs"),
             ("table", None, (
                 ("Mac", "`~/Library/Logs/YesonCheck`"),
                 ("Windows", "`%LOCALAPPDATA%\\YesonCheck\\logs`"),
             )),
             ("list", (
                 "Each window creates one `yesoncheck_<date>_<number>.log` file. Files older than 30 days are deleted automatically.",
                 "If an error dialog appeared, please send the text of that dialog as well.",
             )),
             ("h", "Going back to the old method (environment variables)", "env"),
             ("p", "Set an environment variable below and **start the app again**; that feature then goes back to the old method. "
                   "To undo this, delete the variable and start the app again."),
             ("table", ("Environment variable", "What it does"), (
                 ("`YESONCHECK_MOVIE_SOURCE=cv2`", "Turns off all the fast ProRes playback and opens files the old way."),
                 ("`YESONCHECK_FRAME_CACHE=ring`", "Does not read the whole video into memory (the fast decoder stays as it is)."),
                 ("`YESONCHECK_MAC_NATIVE=off`", "(Mac) Opens files with the ffmpeg method instead of VideoToolbox, for that run only."),
                 ("`YESONCHECK_MAC_COLOR=off`", "(Mac) Turns off QuickTime-matching color for that run only (H.264 opens the earlier way too)."),
                 ("`YESONCHECK_MAC_FAST_SEEK=off`", "(Mac) Turns off fast seeking for that run only."),
                 ("`YESONCHECK_MAC_H264_CACHE=off`", "(Mac) Turns off 4K H.264 memory for that run only."),
                 ("`YESONCHECK_VIDEO_ITEM=pixmap`", "(Mac) Draws the picture the old way."),
                 ("`YESONCHECK_VIEWPORT=raster`", "(Windows) Draws the picture on the CPU."),
                 ("`YESONCHECK_SHOT_HOST=overlay`", "(Windows) Draws a screenshot frame over the video in a separate window as before, not inside the player window."),
             )),
             ("note", "**Setting an environment variable on Windows** — Settings (설정) → System (시스템) → About (정보) → "
                      "Advanced system settings (고급 시스템 설정) → Environment Variables (환경 변수) → under User variables "
                      "(사용자 변수), click **New** (새로 만들기). Or run `setx YESONCHECK_MOVIE_SOURCE cv2` in Command Prompt."),
             ("note", "**Setting an environment variable on Mac** — start the executable inside the app from Terminal: "
                      "`YESONCHECK_MAC_NATIVE=off \"<app location>/YesonCheck_Autocut_Intel.app/Contents/MacOS/YesonCheck_Autocut\"` "
                      "(for the Apple Silicon app, `_AppleSilicon.app`). It applies to that run only."),
         )),
)
