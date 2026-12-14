"""tools/raw/*.txt の本文が、取得時にページ側で計算したチェックサムと一致するか確認する。"""
import glob, os, sys

def fnv1a_utf16(s: str) -> str:
    h = 0x811C9DC5
    for unit in s.encode("utf-16-le").hex(" ", 2).split():
        u = int(unit[2:4] + unit[0:2], 16)
        h ^= u
        h = (h * 0x01000193) & 0xFFFFFFFF
    return format(h, "x")

def check(path):
    with open(path, encoding="utf-8") as f:
        head, _, body = f.read().partition("\n")
    slug, name, n, want = head.lstrip("# ").split("|")
    body = body.rstrip("\n")
    got = fnv1a_utf16(body)
    lines = body.split("\n")
    ok = got == want and len(lines) == int(n)
    print(f"{'OK ' if ok else 'NG '} {slug:12s} {len(lines)}/{n} {got}/{want}")
    return ok

if __name__ == "__main__":
    paths = sys.argv[1:] or sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw", "*.txt")))
    sys.exit(0 if all([check(p) for p in paths]) else 1)
