# Optional Mac browser scanner for a user-owned Substack draft.
# Set SCRIBE_SCAN_DRAFT_URL and SCRIBE_SCAN_TAB_TITLE to the exact draft you own.
# The browser and input driver must be installed locally.
import html
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PID, WIN = 0, 0                                  # found at every run: find_window()
SESSION = "pg%d" % os.getpid()                   # a driver session ends when idle; each run uses its own
SOCK = os.path.expanduser(os.environ.get("SCRIBE_CUA_DRIVER_SOCKET", "~/.cache/cua-driver/cua-driver.sock"))   # the app's daemon; it holds the permissions
AXTOOL = os.environ.get("SCRIBE_AXTOOL_BIN", "")
DRAFT_URL = os.environ.get("SCRIBE_SCAN_DRAFT_URL", "")
# One lock for every caller on this Mac that puts input on the screen.
LOCK = os.path.expanduser(os.environ.get("SCRIBE_LOCK", "~/.cache/scribed/screen-lock"))
TAB = os.environ.get("SCRIBE_SCAN_TAB_TITLE", "")


def call(tool, args, timeout=90):
    cmd = ["cua-driver", "call"]
    if os.path.exists(SOCK):
        cmd += ["--socket", SOCK]
    r = subprocess.run(cmd + [tool, json.dumps(args)], capture_output=True, text=True, timeout=timeout)
    text = r.stdout.strip()
    try:
        return json.loads(text), text
    except ValueError:
        return None, (text + "\n" + r.stderr.strip()).strip()


def windows():
    data, raw = call("list_windows", {"app": os.environ.get("SCRIBE_BROWSER_APP", "Brave Browser")})
    if not data:
        raise SystemExit("cannot list the browser's windows: " + raw[:300])
    return [w for w in data.get("windows", []) if w.get("layer") == 0]


def find_window():
    """The Brave window that holds the scan draft: the one showing it, else the only window (its tab is selected
    by name afterwards)."""
    global PID, WIN
    if not TAB:
        raise SystemExit("Set SCRIBE_SCAN_TAB_TITLE to your draft tab title")
    ws = windows()
    if not ws:
        raise SystemExit("Brave is not running: open the private draft first (%s)" % DRAFT_URL)
    showing = [w for w in ws if (w.get("title") or "").startswith(TAB)]
    pick = showing[0] if showing else ws[0]
    PID, WIN = pick["pid"], pick["window_id"]


def steps(batch, observe=None, delay=1500):
    args = {"pid": PID, "window_id": WIN, "session": SESSION, "delivery_mode": "foreground", "steps": batch,
            "delay_ms": delay}
    if observe is not None:
        args["observe"] = observe
    return call("run_steps", args)


def close_dialogs():
    # the scanner's refusal of a short text: its "Ok" button, pressed only while "Not enough text" is on the page
    steps([{"click": {"role": "button", "name": "Ok"},
            "wait_for": {"text": "Not enough text", "timeout_ms": 1000}}], delay=400)
    # the scan's result dialog: its "close" button, pressed only while "Analysis by" is on the page
    steps([{"click": {"role": "button", "name": "close", "nth": 0},
            "wait_for": {"text": "Analysis by", "timeout_ms": 1200}}], delay=400)
    # the publish dialog: Cancel only when a known publish control is present.
    # Substack now labels the control "Send to subscribers now" on this draft.
    steps([{"click": {"role": "button", "name": "Cancel"},
            "wait_for": {"text": "Send to everyone now", "timeout_ms": 1200}}], delay=400)
    steps([{"click": {"role": "button", "name": "Cancel"},
            "wait_for": {"text": "Send to subscribers now", "timeout_ms": 1200}}], delay=400)


def editor():
    """the editor's body as the driver reports it (role, label, value, frame), or None when the page does not show it"""
    data, raw = call("get_window_state", {"pid": PID, "window_id": WIN, "session": SESSION, "max_elements": 700,
                                          "include_screenshot": False, "tree_format": "elements"})
    for el in (data or {}).get("elements", []):
        if el.get("role") == "AXTextArea" and (el.get("label") or "").startswith("Start writing"):
            return el
    return None


def body_words():
    el = editor()
    return None if el is None else len((el.get("value") or "").split())


def window_box():
    for w in windows():
        if w.get("window_id") == WIN:
            return w.get("bounds"), (w.get("title") or "")
    raise SystemExit("the scan window %d is gone" % WIN)


def under(px, py):
    """what the system reports under a screen point: the element and its parents, one per line"""
    if not os.path.exists(AXTOOL):
        return None
    r = subprocess.run([AXTOOL, "at", str(px), str(py)], capture_output=True, text=True, timeout=15)
    return r.stdout


def editor_point():
    """A screen point inside the editor's body, wherever the window sits and whatever its size, confirmed by the
    system to lie on the editor's text area and on nothing else."""
    box, _ = window_box()
    left, right = box["x"] + 12, box["x"] + box["width"] - 12
    top, bottom = box["y"] + 190, box["y"] + box["height"] - 80      # under the toolbars, above the bottom bar
    el = editor()
    if el is None or not el.get("frame"):
        raise SystemExit("the draft does not show its editor: nothing was scanned")
    f = el["frame"]
    x1, x2 = max(f["x"], left), min(f["x"] + f["w"], right)
    y1, y2 = max(f["y"], top), min(f["y"] + f["h"], bottom)
    if x2 - x1 <= 20 or y2 - y1 <= 12:
        raise SystemExit("the editor's body is not on screen in the scan window (%dx%d): nothing was scanned"
                         % (box["width"], box["height"]))
    for fy in (0.5, 0.25, 0.75, 0.1, 0.9):
        px, py = int((x1 + x2) / 2), int(y1 + (y2 - y1) * fy)
        chain = under(px, py)
        if chain is None or "AXTextArea" in chain:
            return px, py
    raise SystemExit("no point of the editor's body is free of other controls: nothing was scanned")


def show_editor():
    """Make the draft's tab the one showing and its editor present; reload the page once if the editor is missing
    (a settings view left open by an interrupted run)."""
    _, t = window_box()
    if not t.startswith(TAB):
        data, raw = steps([{"click": {"role": "radiobutton", "name": TAB, "nth": 0}}], delay=800)
        time.sleep(1.5)
        _, t = window_box()
        if not t.startswith(TAB):
            raise SystemExit("could not bring the scan draft's tab forward: " + raw[:300])
    close_dialogs()
    if editor() is not None:
        return
    steps([{"tool": "hotkey", "args": {"pid": PID, "window_id": WIN, "keys": ["cmd", "r"],
                                       "delivery_mode": "foreground"}}], delay=500)
    for _ in range(12):
        time.sleep(1.5)
        if editor() is not None:
            return
    raise SystemExit("the draft does not show its editor after a reload: nothing was scanned")


QUEUE = os.path.join(os.path.dirname(LOCK), "queue")
# Who holds the lock: this scan's process id while it scans. Tools/ops/screen-lock writes its session's id here
# and refuses to release or refresh a lock held by another live process (16 November 2026, 05:40).
OWNER = os.path.join(os.path.dirname(LOCK), "owner")


def _owner_is_me():
    try:
        return open(OWNER).read().split()[0] == str(os.getpid())
    except (OSError, IndexError):
        return False


def _clear_owner():
    try:
        os.remove(OWNER)
    except OSError:
        pass


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _first_ticket():
    """The oldest ticket whose process is alive; tickets of dead processes are cleared on the way."""
    for name in sorted(os.listdir(QUEUE)):
        try:
            pid = int(name.rsplit("-", 1)[1])
        except (IndexError, ValueError):
            continue
        if _alive(pid):
            return name
        try:
            os.remove(os.path.join(QUEUE, name))
        except OSError:
            pass
    return None


def take_lock():
    """The screen lock, in order of arrival. Until 14 November 16:25 every waiter polled every two seconds
    and a job scanning back to back took the lock again before anyone else looked: one chat's series kept
    another chat's scans and the engineer's control scan out for twenty minutes. Now each waiter holds a
    ticket (milliseconds and pid) in QUEUE and only the oldest live ticket may take the lock; Tools/ops/
    screen-lock follows the same rule."""
    os.makedirs(QUEUE, exist_ok=True)
    mine = "%013d-%d" % (int(time.time() * 1000), os.getpid())
    open(os.path.join(QUEUE, mine), "w").close()
    waited = 0.0
    try:
        while True:
            if _first_ticket() == mine:
                try:
                    os.mkdir(LOCK)
                    with open(OWNER, "w") as f:
                        f.write(str(os.getpid()) + "\n")
                    return
                except FileExistsError:
                    try:
                        age = time.time() - os.path.getmtime(LOCK)
                        # A recorded dead owner cannot use the screen. Reclaim that
                        # orphan after 20 seconds; retain the five-minute threshold
                        # for living or unidentified holders.
                        try:
                            recorded = int(open(OWNER).read().split()[0])
                            dead_owner = not _alive(recorded)
                        except (OSError, ValueError, IndexError):
                            dead_owner = False
                        stale = age > 300 or (dead_owner and age > 20)
                        if stale and os.path.isdir(LOCK):
                            _clear_owner()
                            os.rmdir(LOCK)
                            continue
                        if stale:
                            os.remove(LOCK)          # a stray file at the lock path
                            continue
                    except OSError:
                        pass
            time.sleep(0.3)
            waited += 0.3
            if waited > 900:
                raise SystemExit("the screen lock did not come free in fifteen minutes")
    finally:
        try:
            os.remove(os.path.join(QUEUE, mine))
        except OSError:
            pass


def main():
    src = sys.argv[1]
    paras = [x.strip() for x in open(src, encoding="utf-8").read().split("\n") if x.strip()]
    rng = ""
    if len(sys.argv) > 3:
        a, b = int(sys.argv[2]), int(sys.argv[3])
        paras, rng = paras[a - 1:b], "%d-%d" % (a, b)
    words = sum(len(p.split()) for p in paras)
    if words < 110:
        # measured: 98 words is refused ("Not enough text"), 119 is scanned
        raise SystemExit("%d words: the scanner refuses a text this short. Give it at least 110 words "
                         "(put two paragraphs in one file, or scan a range)." % words)
    doc = '<meta charset="utf-8">' + "".join("<p>%s</p>" % html.escape(p, quote=False) for p in paras)

    take_lock()
    try:
        find_window()
        clip = os.path.join(HERE, "_clip_%d.html" % os.getpid())
        open(clip, "w", encoding="utf-8").write(doc)
        subprocess.run([sys.executable, os.path.join(HERE, "clip_html.py"), clip], check=True, capture_output=True)
        os.remove(clip)

        # the browser window stays in front for the whole scan, so the two key chords cannot land elsewhere
        call("bring_to_front", {"pid": PID, "window_id": WIN, "session": SESSION})
        time.sleep(0.6)
        show_editor()

        paste = [
            {"tool": "hotkey", "args": {"pid": PID, "window_id": WIN, "keys": ["cmd", "a"], "delivery_mode": "foreground"}},
            {"tool": "hotkey", "args": {"pid": PID, "window_id": WIN, "keys": ["cmd", "v"], "delivery_mode": "foreground"}},
        ]

        def focus_editor():
            # An accessibility press does not move the keyboard out of the address bar. So: raise this window, find
            # a point the system confirms as the editor's text area, check this window is the top one there, click.
            call("bring_to_front", {"pid": PID, "window_id": WIN, "session": SESSION})
            time.sleep(0.5)
            px, py = editor_point()
            top = subprocess.run(["osascript", "-l", "JavaScript", os.path.join(HERE, "topat.js"), str(px), str(py)],
                                 capture_output=True, text=True, timeout=20).stdout.strip()
            if not top.startswith("%d " % WIN):
                raise SystemExit("another window is over the editor at %d,%d (%s): nothing was scanned" % (px, py, top))
            click_bin = os.environ.get("SCRIBE_CLICLICK_BIN", "/opt/homebrew/bin/cliclick")
            subprocess.run([click_bin, "c:%d,%d" % (px, py)], check=True)
            time.sleep(0.5)

        held = None
        for attempt in (1, 2, 3):
            focus_editor()
            steps(paste, delay=1200)
            time.sleep(1.2)
            held = body_words()
            if held == words:
                break
        else:
            raise SystemExit("the draft's body holds %s words after the paste, not %d: nothing was scanned" % (held, words))

        batch = [
            {"click": {"role": "button", "name": "Continue"}, "wait_for": {"text": "Saved", "timeout_ms": 9000}},
            {"click": {"role": "button", "name": "Scan for AI text"}, "timeout_ms": 9000,
             "expect": [{"text": "Analysis by", "timeout_ms": 10000}]},
        ]
        data, raw = steps(batch, observe={"include_screenshot": False, "since": None, "query": "%", "max_elements": 700})
        nums = []
        if data:
            tree = (((data.get("observation") or {}).get("state") or {}).get("tree_markdown")) or ""
            nums = [int(x) for x in re.findall(r'AXStaticText = "(\d+)%"', tree)]
        if len(nums) != 3:
            # the scan can take longer than the batch waits on a long text: read once more
            for _ in range(8):
                time.sleep(3)
                d2, r2 = call("get_window_state", {"pid": PID, "window_id": WIN, "query": "%", "include_screenshot": False,
                                                   "max_elements": 700, "session": SESSION})
                tree = (d2 or {}).get("tree_markdown") or ""
                nums = [int(x) for x in re.findall(r'AXStaticText = "(\d+)%"', tree)]
                if len(nums) == 3:
                    break
        close_dialogs()
        if len(nums) != 3:
            report = json.dumps((data or {}).get("steps"))[:900] if data else raw[:900]
            raise SystemExit("no result read. Steps: " + report)
        ai, assisted, human = nums
        line = "AI %d  assisted %d  human %d   (%d words, %d paragraphs)  %s %s" % (
            ai, assisted, human, words, len(paras), os.path.basename(src), rng)
        print(line)
        with open(os.path.join(HERE, "log.tsv"), "a", encoding="utf-8") as log:
            log.write("\t".join([time.strftime("%Y-%m-%d %H:%M:%S"), os.path.abspath(src), rng, str(words),
                                 str(ai), str(assisted), str(human)]) + "\n")
    finally:
        # give the lock back only if it is still this scan's: a lock broken as abandoned and taken by someone else
        # is theirs now
        if _owner_is_me():
            _clear_owner()
            try:
                os.rmdir(LOCK)
            except OSError:
                pass


if __name__ == "__main__":
    main()
