"""extract_all.js の出力（「@@ <ファイル名>」の行で区切った全ファイル）を tools/ の各ファイルに振り分ける。

  python tools/apply_bundle.py tools/bundle.txt
  python tools/apply_bundle.py tools/bundle.txt --dry-run   （書き込まずに、変わるファイルだけ出す）

tools/raw/*.txt はチェックサムを確かめてから書く（1つでも合わなければ何も書かない）。
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from verify_raw import fnv1a_utf16  # noqa: E402

ALLOWED = re.compile(r"^(raw|raw_frames|raw_cmd|raw_en)/[a-z_]+\.txt$|^raw_(props|notes)\.txt$")


def split_bundle(text: str) -> dict:
    files, name, buf = {}, None, []
    for line in text.replace("\r\n", "\n").split("\n"):
        if line.startswith("@@ "):
            if name:
                files[name] = "\n".join(buf)
            name, buf = line[3:].strip(), []
        elif name is not None:
            buf.append(line)
    if name:
        files[name] = "\n".join(buf)
    # 備考は空欄の技が空行になるので、末尾の空行も削らない（区切りの改行だけ。無ければ足す）
    return {k: v if v.endswith("\n") else v + "\n" for k, v in files.items()}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    if not args:
        sys.exit(__doc__)
    with open(args[0], encoding="utf-8") as f:
        files = split_bundle(f.read())
    bad = [k for k in files if not ALLOWED.match(k)]
    if bad:
        sys.exit(f"知らないファイル名: {bad}")
    ng = []
    for k, v in files.items():
        if k.startswith("raw/"):
            head, _, body = v.partition("\n")
            slug, _, n, want = head.lstrip("# ").split("|")
            body = body.rstrip("\n")
            if fnv1a_utf16(body) != want or len(body.split("\n")) != int(n):
                ng.append(slug)
    if ng:
        sys.exit(f"チェックサムが合いません（貼り付けミス？）: {ng}")
    changed = []
    for k, v in sorted(files.items()):
        path = os.path.join(HERE, *k.split("/"))
        old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
        if old == v:
            continue
        changed.append(k + ("（新規）" if old is None else ""))
        if not dry:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(v)
    print(f"{len(files)} ファイル中 {len(changed)} ファイルが変わりました" + ("（--dry-run なので書いていません）" if dry else ""))
    for k in changed:
        print("  " + k)


if __name__ == "__main__":
    main()
