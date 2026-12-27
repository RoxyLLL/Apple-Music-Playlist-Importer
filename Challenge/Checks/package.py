"""Build a self-contained review ZIP and a separate, offline browser companion."""
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parents[1]
build = root / "build"
data = json.loads((build / "matches.json").read_text(encoding="utf-8"))
template = (root / "Preview/template.html").read_text(encoding="utf-8")
assert template.count("__MATCH_DATA__") == 1
model = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
(build / "MelodyBridge-Preview.html").write_text(template.replace("__MATCH_DATA__", model), encoding="utf-8")

with ZipFile(build / "MelodyBridge-Review.zip", "w", ZIP_DEFLATED) as archive:
    for folder in ("MelodyBridge", "MelodyBridge.xcodeproj", "UITests"):
        for file in sorted((root / folder).rglob("*")):
            if file.is_file() and file.suffix in (".swift", ".pbxproj", ".xcscheme", ".png", ".json"):
                archive.write(file, "MelodyBridge/" + file.relative_to(root).as_posix())
    archive.write(root / "Readme.txt", "MelodyBridge/Readme.txt")
