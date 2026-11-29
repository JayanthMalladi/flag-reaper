import sys
sys.path.insert(0, ".")

from reaper.coderefs import scan_flag_refs
from reaper.classify import Class, classify
from reaper.codemod.ts import reap_ts
from reaper.codemod.py import reap_py
from reaper.testprune import prune_test_text
from pathlib import Path

ROOT = Path("D:/hermes/toggle-wars/flag-reaper")
demo = ROOT / "demo-app"
flag_code = "legacyDiscountBanner"
flag_name = "legacy_discount_banner"

# Simulate what reap --dry-run does
files = scan_flag_refs(demo, flag_code, flag_name)
print(f"Files with flag refs: {len(files)}")
for p in sorted(files):
    print(" ", p.relative_to(ROOT))

count = 0
for path in sorted(files):
    raw = path.read_bytes()
    is_crlf = b"\r\n" in raw
    text = raw.decode("utf-8").replace("\r\n", "\n")
    lang = "py" if path.suffix == ".py" else "ts"
    if "tests" in str(path) or path.name.startswith("test_"):
        new = prune_test_text(text, flag_code, False, lang)
    else:
        new = reap_ts(text, flag_code, False) if lang == "ts" else reap_py(text, flag_code, False)
    if new != text:
        count += 1
        print(f"REAPED: {path.relative_to(ROOT)}")
        # show diff summary
        for i, (a, b) in enumerate(zip(text.splitlines(), new.splitlines())):
            if a != b:
                print(f"  L{i+1}: {a!r} -> {b!r}")
                break
        for i, ln in enumerate(new.splitlines()):
            if i < len(text.splitlines()):
                if ln != text.splitlines()[i]:
                    print(f"  +L{i+1}: {ln!r}")
                    break
            else:
                print(f"  +L{i+1}: {ln!r}")
                break
    else:
        print(f"UNCHANGED: {path.relative_to(ROOT)}")

print(f"\nTotal files that would be rewritten: {count}")
