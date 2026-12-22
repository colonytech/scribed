# usage: python3 clip_html.py FILE.html     -> puts the file on the clipboard as HTML, with its plain text beside it
#        python3 clip_html.py FILE.png      -> puts the image on the clipboard
# The AppleScript goes to osascript on standard input; nothing is passed as an argument.
import re
import subprocess
import sys

path = sys.argv[1]
data = open(path, "rb").read()
if path.lower().endswith(".png"):
    script = 'set the clipboard to (read (POSIX file "%s") as «class PNGf»)\nreturn "image"\n' % path.replace('"', '\\"')
else:
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", data.decode("utf-8"))).strip()
    plain = plain.replace("\\", "\\\\").replace('"', '\\"')
    script = 'set the clipboard to {«class HTML»:«data HTML%s», string:"%s"}\nreturn "html"\n' % (data.hex().upper(), plain[:20000])
r = subprocess.run(["osascript", "-"], input=script, capture_output=True, text=True)
print((r.stdout.strip() or r.stderr.strip()[:200]), len(data), "bytes")
sys.exit(r.returncode)
