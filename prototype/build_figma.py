"""Make Figma-ready static screens from the interactive prototype.

Each screen = one interactive page opened in a given state, rendered in headless
Chrome, then saved with CSS inlined and all scripts removed.

Run:  python3 build_figma.py
"""
import pathlib, re, subprocess

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
ROOT = pathlib.Path(__file__).parent
SRC, OUT = ROOT / "interactive", ROOT / "figma"

SCREENS = [
    ("01-library",         "index.html",       ""),
    ("02-preferences",     "preferences.html", ""),
    ("03-add-paper",       "add.html",         ""),
    ("04-reader-explain",  "reader.html",      "state=explain"),
    ("05-reader-ask",      "reader.html",      "state=ask"),
    ("06-reader-note",     "reader.html",      "state=note"),
    ("07-reader-settings", "reader.html",      "state=settings"),
    ("08-review",          "review.html",      "state=compare"),
]

css = (SRC / "style.css").read_text()
OUT.mkdir(exist_ok=True)
for old in OUT.glob("*.html"):
    old.unlink()

for name, page, query in SCREENS:
    url = (SRC / page).resolve().as_uri() + (f"?{query}" if query else "")
    html = subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--window-size=1440,1100",
         "--virtual-time-budget=2000", "--dump-dom", url],
        capture_output=True, text=True, check=True).stdout
    html = re.sub(r"<script\b.*?</script>", "", html, flags=re.S)
    html = html.replace('<link rel="stylesheet" href="style.css">', f"<style>\n{css}\n</style>")
    html = re.sub(r'<div id="toast"[^>]*></div>', "", html)
    (OUT / f"{name}.html").write_text("<!DOCTYPE html>\n" + html)
    print("wrote", f"figma/{name}.html")
