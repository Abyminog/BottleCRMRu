"""Проверка обновлений по доверенной базе. Содержимое PR читается только как данные."""

import re
import subprocess
import sys

# Имена заданий и ссылки из проверенных workflow. У extensions нет отдельных ссылок.
OWNED = {
    "l10n-ru": {
        ".github/workflows/sync-upstream.yml": {"sync-workflows": ["actions/create-github-app-token"]},
        ".github/workflows/promote.yml": {
            "promote": ["actions/create-github-app-token", "actions/create-github-app-token"]
        },
        ".github/workflows/verify-pr.yml": {
            "backend": ["actions/checkout", "astral-sh/setup-uv"],
            "frontend": ["actions/checkout", "actions/setup-node", "pnpm/action-setup"],
            "mobile": ["actions/checkout", "subosito/flutter-action"],
            "containers": ["actions/checkout"],
        },
        ".github/workflows/runtime-images.yml": {
            "build": ["actions/checkout", "actions/cache/save"],
            "android": ["actions/checkout", "subosito/flutter-action", "actions/cache/save"],
            "publish": ["actions/cache/restore", "actions/cache/restore", "actions/upload-artifact"],
        },
    },
    "extensions": {},
}
PIN = re.compile(r"(      - |        )uses: ([\w./-]+)@([0-9a-f]{40})(?: +# v[0-9.]+)?")


def git(*args):
    return subprocess.check_output(["git", *args], timeout=30).decode("utf-8")


def pin_updates(before, after, trusted):
    lines = before.split("\n")
    proposed = after.split("\n")
    if len(lines) != len(proposed):
        return None
    job, found, result = None, {}, []
    for pos, (old, new) in enumerate(zip(lines, proposed), 1):
        if header := re.fullmatch(r"  ([\w-]+):", old):
            job = header[1]
        previous = PIN.fullmatch(old)
        if previous:
            found.setdefault(job, []).append(previous[2])
        if old == new:
            continue
        replacement = PIN.fullmatch(new)
        if (not previous or not replacement or previous.groups()[:2] != replacement.groups()[:2]
                or previous[3] == replacement[3]):
            return None
        result.append((pos, job, previous[2]))
    return result if found == trusted else None


def inspect(branch, base, head):
    start = git("merge-base", base, head).strip()
    diff = git("diff", "--raw", "--no-renames", "--no-abbrev", "-z", start, head).split("\0")
    trusted = OWNED[branch]
    review = False
    known = []
    for meta, path in zip(diff[0:-1:2], diff[1::2], strict=True):
        old_mode, new_mode, old, new, status = meta.split()
        if path not in trusted or status != "M" or old_mode[1:] != new_mode or new_mode != "100644":
            review = True
            continue
        if git("rev-parse", f"{base}:{path}").strip() != old or int(git("cat-file", "-s", new)) > 262144:
            review = True
            continue
        hits = pin_updates(git("cat-file", "blob", old), git("cat-file", "blob", new), trusted[path])
        if not hits:
            review = True
        else:
            known.extend((path, *hit) for hit in hits)
    for path, pos, job, name in known:
        print(f"{path}:{pos} {job} {name}")
    if review or not known:
        print("::warning::Требуется ручная проверка состава PR и выделение собственных изменений.")
        return False
    print("Обновлены только собственные ссылки. Требуется проверка новых SHA и результата verify.")
    return True


if __name__ == "__main__":
    if not inspect(*sys.argv[1:]):
        raise SystemExit(1)
