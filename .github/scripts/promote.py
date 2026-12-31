"""Перенос проверенных версий в рабочие ветки. Выполнять только из доверенной ветки."""

import calendar
import json
import os
import re
import subprocess
import sys
import time

FORK = "Abyminog/BottleCRMRu"
OFFICIAL = "Django-CRM/Django-CRM"
BASE_TAG = "v1.67.1"
BASE_SHA = "79119dac3e37507c5632ff4526a1fd009be78c6f"
VERSION = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
SHA = re.compile("[0-9a-f]{40}")


class Hold(Exception):
    """Перенос требует проверки."""


class AwaitMirror(Hold):
    """Версия подтверждена, но зеркало ещё не содержит её коммит."""


class ManualReview(Hold):
    """Проверка состоялась, решение по конкретному PR принимает владелец."""

    def __init__(self, pr, code, message):
        super().__init__(message)
        self.pr = pr
        self.code = code


class VerificationFailed(Hold):
    """Проверка текущей пары коммитов завершилась ошибкой."""


def require(condition, reason):
    if not condition:
        raise Hold(reason)


def api(path, *, repo=FORK, method="GET", body=None, pages=False):
    if pages:
        rows = []
        for number in range(1, 101):
            page = api(f"{path}&page={number}", repo=repo)
            require(isinstance(page, list), "Некорректная страница GitHub")
            rows.extend(page)
            if len(page) < 100:
                return rows
        raise Hold("Превышен лимит истории")
    args = ["gh", "api", "--method", method, f"repos/{repo}/{path}"]
    if body is not None:
        args += ["--input", "-"]
    result = subprocess.run(args, input=json.dumps(body) if body is not None else None,
                            text=True, capture_output=True, timeout=90, check=True)
    if method == "DELETE" and not result.stdout.strip():
        return None
    return json.loads(result.stdout)


def git(*args):
    return subprocess.check_output(["git", *args], timeout=90, text=True).strip()


def ancestor(old, new):
    rc = subprocess.run(["git", "merge-base", "--is-ancestor", old, new], timeout=30).returncode
    require(rc in (0, 1), "Не удалось проверить родство коммитов")
    return rc == 0


def official_tags():
    tags = {}
    for line in git("ls-remote", "--tags", f"https://github.com/{OFFICIAL}.git").splitlines():
        sha, ref = line.split()
        name = ref.removeprefix("refs/tags/").removesuffix("^{}")
        if ref.endswith("^{}") or name not in tags:
            tags[name] = sha
    return tags


def version(tag):
    return tuple(map(int, VERSION.fullmatch(tag).groups()))


def has_commit(sha):
    # В частичном клоне не запрашивать у форка ещё не зеркалированный объект.
    kind = subprocess.check_output(
        ["git", "cat-file", "--batch-check=%(objecttype)"], input=sha + "\n",
        text=True, timeout=30, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
    ).strip()
    require(kind in ("commit", sha + " missing"), "Не удалось проверить тип объекта релиза")
    return kind == "commit"


def next_release(releases, tags, mirror, accepted, recorded, deferred=None):
    require(tags.get(BASE_TAG) == BASE_SHA and ancestor(BASE_SHA, accepted),
            "Нарушена история принятого релиза")
    for tag, pinned in recorded.items():
        require(tags.get(tag) == pinned, "Официальный тег перенесён или удалён")
    stable = {}
    for release in releases:
        if release["draft"] or release["prerelease"] or not release["published_at"]:
            continue
        tag = release["tag_name"]
        if not VERSION.fullmatch(tag):
            require(release["published_at"] < "2026-12-28T03:57:49Z", "Неизвестный формат релиза")
            continue
        if version(tag) <= version(BASE_TAG):
            continue
        sha = tags.get(tag)
        require(sha and SHA.fullmatch(sha), "Не найден официальный тег")
        target = release["target_commitish"]
        require(not SHA.fullmatch(target) or target == sha, "Тег и опубликованный SHA не совпадают")
        stable[tag] = sha
    for tag, pinned in (deferred or {}).items():
        require(stable.get(tag) == pinned, "Отложенный релиз изменён или снят с публикации")
    for tag in sorted(stable, key=version):
        sha = stable[tag]
        if not has_commit(sha):
            raise AwaitMirror(tag, sha)
        require(ancestor(BASE_SHA, sha), "Релиз вне истории исходной версии")
        if ancestor(sha, accepted):
            continue
        if not ancestor(sha, mirror):
            raise AwaitMirror(tag, sha)
        return tag, sha
    return None


DEFERRED = "deferred-release/"


def deferred_releases():
    # Служебная ветка всегда указывает на известную базу. SHA релиза
    # хранится в имени, так как самого объекта в форке может ещё не быть.
    prefix = "refs/heads/" + DEFERRED
    result = {}
    for row in api("git/matching-refs/heads/" + DEFERRED):
        tag, _, sha = row["ref"].removeprefix(prefix).partition("/")
        require(row["ref"].startswith(prefix) and VERSION.fullmatch(tag) and SHA.fullmatch(sha)
                and row["object"]["sha"] == BASE_SHA and tag not in result,
                "Проверьте служебные ветки отложенных релизов")
        result[tag] = sha
    return result


def forget(tag, sha):
    ref = f"{DEFERRED}{tag}/{sha}"
    require(live(ref) == BASE_SHA, "Служебная ветка изменена вручную")
    api("git/refs/heads/" + ref, method="DELETE")


RELEASE = re.compile(r"transfer/release/(v\d+\.\d+\.\d+)/([0-9a-f]{40})")
EXTENSION = re.compile(r"transfer/extensions/([0-9a-f]{40})")
REVIEW_RULES = (
    ("migration", r"(?:^|/)(?:migrations?|alembic|database|postgres(?:ql)?|schema)(?:/|$)|\.sql$",
     "Проверьте изменения базы данных вручную"),
    ("automation", r"(?:^|/)\.github(?:/|$)", "Проверьте изменения автоматизации вручную"),
    ("infrastructure", r"(?:^|/)(?:infra(?:/|$)|(?:docker-)?compose[^/]*\.ya?ml$|Dockerfile(?:\.|$))",
     "Проверьте изменения инфраструктуры вручную"),
)


def tip(branch):
    return git("rev-parse", "refs/heads/" + branch)


def live(branch):
    return api("git/ref/heads/" + branch)["object"]["sha"]


def owned(pr, bot):
    return (pr["user"]["login"] == bot and pr["user"]["type"] == "Bot"
            and pr["base"]["repo"]["full_name"] == FORK
            and (pr["head"]["repo"] or {}).get("full_name") == FORK)


def history(pulls, bot):
    recorded = {}
    pending = {}
    for pr in pulls:
        ref, target = pr["head"]["ref"], pr["base"]["ref"]
        if not ref.startswith("transfer/"):
            continue
        if not owned(pr, bot):
            require(pr["state"] != "open", "Посторонний PR в пространстве переноса")
            continue
        if match := RELEASE.fullmatch(ref):
            tag, sha = match.groups()
            require(target == "l10n-ru" and recorded.setdefault(tag, sha) == sha,
                    "Изменились цель или тег переноса")
        else:
            require(EXTENSION.fullmatch(ref) and target == "extensions", "Неизвестная ветка переноса")
        if pr["state"] == "open":
            require(target not in pending, "Несколько открытых PR одного направления")
            pending[target] = pr
    return recorded, pending


def propose(pulls, target, ref, sha, title, *, deferred_tag=None):
    require(not any(p["head"]["ref"] == ref and p["base"]["ref"] == target for p in pulls),
            "Для этого источника PR уже существовал. Проверьте историю вручную")
    refs = api("git/matching-refs/heads/" + ref)
    exact = [r for r in refs if r["ref"] == "refs/heads/" + ref]
    if exact:
        require(exact[0]["object"]["sha"] == sha, "Ветка переноса изменена вручную")
    else:
        api("git/refs", method="POST", body={"ref": "refs/heads/" + ref, "sha": sha})
    require(live(ref) == sha, "Изменился источник PR")
    pr = api("pulls", method="POST", body={"head": ref, "base": target, "title": title,
             "body": f"Исходный коммит {sha}. Слияние после проверки verify."})
    print(f"Открыт PR #{pr['number']} в {target}")
    if deferred_tag:
        forget(deferred_tag, sha)
    for _ in range(4):
        if pr.get("mergeable") is not None:
            break
        time.sleep(2)
        pr = api(f"pulls/{pr['number']}")
    if pr.get("mergeable") is False:
        raise ManualReview(pr, "conflict", "Конфликт Git. Нужна ручная проверка PR")
    if pr.get("mergeable") is not True:
        print(f"::error::PR #{pr['number']} — Совместимость нового PR не определена")
        raise Hold("Требуется проверка нового PR")
    return pr


def verify(pr, base):
    head = pr["head"]["sha"]
    path = f"actions/workflows/verify-pr.yml/runs?event=pull_request&head_sha={head}&per_page=100"
    runs = api(path)
    require(runs["total_count"] <= 100, "Слишком много попыток проверки")
    linked = [run for run in runs["workflow_runs"]
              if run["head_sha"] == head and run["head_branch"] == pr["head"]["ref"]
              and run["head_repository"]["full_name"] == FORK and run["event"] == "pull_request"]
    if not linked:
        require(time.time() - calendar.timegm(time.strptime(pr["created_at"], "%Y-%m-%dT%H:%M:%SZ")) < 3600,
                "Обязательная проверка не запустилась в течение часа")
        return None
    run = max(linked, key=lambda row: (row["id"], row["run_attempt"]))
    require(any(p["number"] == pr["number"] and p["head"]["sha"] == head
                and p["base"]["ref"] == pr["base"]["ref"] and p["base"]["sha"] == base
                for p in run["pull_requests"]), "Проверка не относится к текущей паре коммитов")
    if run["status"] != "completed":
        require(time.time() - calendar.timegm(time.strptime(run["updated_at"], "%Y-%m-%dT%H:%M:%SZ")) < 7200,
                "Проверка не завершилась в течение двух часов")
        return None
    if run["conclusion"] != "success":
        raise VerificationFailed("Проверка PR завершилась без успеха")
    attempt = f"actions/runs/{run['id']}/attempts/{run['run_attempt']}"
    jobs = api(attempt + "/jobs?per_page=100")
    checks = [job for job in jobs["jobs"] if job["name"] == "verify"]
    require(jobs["total_count"] <= 100 and len(checks) == 1 and checks[0]["head_sha"] == head
            and checks[0]["status"] == "completed" and checks[0]["conclusion"] == "success",
            "Нет успешного обязательного verify")
    return attempt


def check_pr(pr, bot, target, ref, head, base):
    require(owned(pr, bot) and pr["state"] == "open" and not pr["draft"]
            and pr["head"]["ref"] == ref and pr["head"]["sha"] == head
            and pr["base"]["ref"] == target and pr["base"]["sha"] == base,
            "Изменились автор, статус или коммиты PR")
    if pr["mergeable"] is False:
        raise ManualReview(pr, "conflict", "Конфликт Git. Нужна ручная проверка PR")


def merge(pr, bot, target, ref, head, tag=None):
    path = f"pulls/{pr['number']}"
    base = tip(target)
    current = api(path)
    for _ in range(3):
        check_pr(current, bot, target, ref, head, base)
        if current["mergeable"] is not None:
            break
        time.sleep(2)
        current = api(path)
    check_pr(current, bot, target, ref, head, base)
    require(current["mergeable"] is True, "Совместимость PR не определена")
    files = api(path + "/files?per_page=100", pages=True)
    require(len(files) == current["changed_files"] and files, "Состав PR не подтверждён")
    require(all(f.get("filename") for f in files), "Не подтверждены пути файлов PR")
    attempt = verify(current, base)
    for code, pattern, message in REVIEW_RULES:
        if any(re.search(pattern, f.get(k, ""), re.I) for f in files for k in ("filename", "previous_filename")):
            raise ManualReview(current, code, message)
    if not attempt:
        print("Ожидание обязательного verify")
        return False
    if tag:
        require(official_tags().get(tag) == head, "Тег изменился во время проверки")
    require(live(target) == base and live(ref) == head, "Ветка изменилась во время проверки")
    require(verify(current, base) == attempt, "Появилась другая попытка verify")
    current = api(path)
    check_pr(current, bot, target, ref, head, base)
    require(current["mergeable"] is True and current["mergeable_state"] == "clean",
            "Для автоматического слияния требуется состояние clean")
    result = api(path + "/merge", method="PUT", body={"sha": head, "merge_method": "merge"})
    require(result["merged"] is True, "GitHub отклонил слияние")
    print(f"Перенос PR #{pr['number']} завершён")
    return True


def extensions(pulls, pr, bot):
    source, target = tip("l10n-ru"), tip("extensions")
    if pr:
        ref = pr["head"]["ref"]
        head = EXTENSION.fullmatch(ref)[1]
        require(ancestor(head, source) and not ancestor(head, target), "Устаревший источник переноса")
        if merge(pr, bot, "extensions", ref, head) and head != source:
            propose(pulls, "extensions", "transfer/extensions/" + source, source, "Перенос изменений l10n-ru")
    elif not ancestor(source, target):
        propose(pulls, "extensions", "transfer/extensions/" + source, source, "Перенос изменений l10n-ru")


def releases(pulls, pr, bot, recorded, retry=False):
    if not pr and os.environ.get("CATCH_UP_ONLY") == "true":
        return
    deferred = deferred_releases()
    if retry and not deferred:
        return
    tags = official_tags()
    base = tip("l10n-ru")
    mirror = tip("upstream")
    for tag, sha in list(deferred.items()):
        require(tags.get(tag) == sha, "Отложенный тег перенесён или удалён")
        if tag in recorded or (has_commit(sha) and ancestor(sha, base)):
            require(recorded.get(tag, sha) == sha, "SHA прежнего PR изменился")
            forget(tag, sha)
            del deferred[tag]
    if retry and (not deferred or pr):
        return
    published = api("releases?per_page=100", repo=OFFICIAL, pages=True)
    try:
        selected = next_release(published, tags, mirror, base, recorded, deferred)
    except AwaitMirror as waiting:
        tag, sha = waiting.args
        require(not pr and tag not in recorded, "Проверьте историю уже предложенного релиза")
        if tag not in deferred:
            if retry:
                return
            api("git/refs", method="POST", body={
                "ref": f"refs/heads/{DEFERRED}{tag}/{sha}", "sha": BASE_SHA})
        print(f"Ожидание синхронизации {tag} ({sha})")
        return
    if not selected:
        require(not pr, "Открытый PR больше не соответствует стабильному релизу")
        return
    tag, sha = selected
    if retry and tag not in deferred:
        return
    ref = f"transfer/release/{tag}/{sha}"
    if not pr:
        if tag in deferred:
            pulls = api("pulls?state=all&per_page=100", pages=True)
            existing, pending = history(pulls, bot)
            if tag in existing:
                require(existing[tag] == sha, "SHA прежнего PR изменился")
                forget(tag, sha)
                return
            require("l10n-ru" not in pending, "Уже открыт перенос другого релиза")
        require(live("l10n-ru") == base and live("upstream") == mirror,
                "Рабочая ветка или зеркало изменились во время проверки")
        require(official_tags().get(tag) == sha, "Тег изменился до открытия PR")
        propose(pulls, "l10n-ru", ref, sha, f"Стабильный релиз {tag}",
                deferred_tag=tag if tag in deferred else None)
    else:
        require(pr["head"]["ref"] == ref, "Изменился порядок релизов")
        merge(pr, bot, "l10n-ru", ref, sha, tag)


def main():
    require(os.environ["GITHUB_REPOSITORY"] == FORK and os.environ["APP_SLUG"], "Неверная установка")
    bot = os.environ["APP_SLUG"] + "[bot]"
    retry = os.environ.get("SYNC_RETRY") == "true"
    pulls = api("pulls?state=all&per_page=100", pages=True)
    recorded, pending = history(pulls, bot)
    failed = False
    for target, operation in (
        ("extensions", lambda: extensions(pulls, pending.get("extensions"), bot)),
        ("l10n-ru", lambda: releases(pulls, pending.get("l10n-ru"), bot, recorded, retry)),
    ):
        if retry and target == "extensions":
            continue
        try:
            operation()
        except ManualReview as exc:
            pr = exc.pr
            print(f"::warning::PR #{pr['number']} — [{exc.code} {pr['head']['sha']}] {exc}")
        except Hold as exc:
            pr = pending.get(target)
            code = "ci" if isinstance(exc, VerificationFailed) else "blocked"
            label = f"PR #{pr['number']} — [{code} {pr['head']['sha']}]" if pr else target + " —"
            print(f"::error::{label} {exc}")
            failed = True
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            print(f"::error::Не удалось подтвердить состояние GitHub для {target}")
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
