"""Update an archived gitlink and keep one receipt per source push. Source code is never executed."""
import json
import os
import re
import subprocess
import tempfile
import time

TARGET = "ljr746736-byte/gitt"
ARCHIVE = "archive/t032-project-20261204"
SOURCES = {
    "sunhuizhangai-oss/price-pilot": "pricepilot-theory",
    "xuyame1978-create/PricePilot": "pricepilot-data",
}


def command(*args, input_text=None, cwd=None, check=True):
    return subprocess.run(args, cwd=cwd, text=True, input=input_text, check=check,
                          stdout=subprocess.PIPE, stderr=None)


def api(path):
    return json.loads(command("gh", "api", path).stdout)


def sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("Expected a full Git commit hash")
    return value


def receipt(source, run_id):
    if not re.fullmatch(r"(0|[1-9][0-9]{0,19})", run_id):
        raise ValueError("Invalid source run ID")
    if run_id == "0":
        return None
    run = api(f"repos/{source}/actions/runs/{run_id}")
    if (run["repository"]["full_name"].lower() != source.lower()
            or run["event"] not in ("push", "workflow_dispatch")
            or run["path"].split("@")[0] != ".github/workflows/notify-team.yml"
            or str(run["id"]) != run_id):
        raise ValueError("Unrecognized source Actions run")
    return {"repository": source, "event": run["event"], "run_id": run_id,
            "source_ref": run["head_branch"], "event_sha": sha(run["head_sha"]),
            "created_at": run["created_at"], "source_run_url": run["html_url"]}


def synchronize(source, run_id):
    name = SOURCES[source]
    info = api(f"repos/{source}")
    if info["private"] or info["full_name"].lower() != source.lower():
        raise ValueError("Expected the public team source")
    event = receipt(source, run_id)
    upstream = f"https://github.com/{source}.git"
    dest_url = f"https://github.com/{TARGET}.git"
    ref = f"refs/heads/{ARCHIVE}"
    slot = f"project-records/team-sources/{name}"
    with tempfile.TemporaryDirectory() as folder:
        def git(*args, **kwargs):
            return command("git", *args, cwd=folder, **kwargs)
        git("init", "-q")
        git("config", "user.name", "PricePilot Team Sync")
        git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
        for attempt in range(5):
            if attempt:
                time.sleep(2 ** attempt)
            # Re-read the destination before the source so a delayed push cannot roll back the snapshot.
            branches = git("ls-remote", "--heads", dest_url, ref).stdout.strip()
            base_ref = ref if branches else "refs/heads/main"
            git("fetch", "-q", "--depth=1", "--filter=blob:none", dest_url, base_ref)
            base = sha(git("rev-parse", "FETCH_HEAD").stdout.strip())
            entry = git("ls-tree", base, "--", slot).stdout
            if not entry.startswith("160000 commit "):
                raise RuntimeError("Archive submodule is missing; restore the reviewed archive branch")
            default_ref = "refs/heads/" + info["default_branch"]
            head = sha(git("ls-remote", "--exit-code", upstream, default_ref).stdout.split()[0])
            git("read-tree", base)
            git("update-index", "--add", "--cacheinfo", f"160000,{head},{slot}")
            data = event if event else {"repository": source, "event": "baseline", "event_sha": head}
            fn = f"run-{run_id}" if event else f"baseline-{head}"
            path = f"project-records/sync-events/{name}/{fn}.json"
            blob = git("hash-object", "-w", "--stdin",
                       input_text=json.dumps(data, ensure_ascii=False, indent=2) + "\n").stdout.strip()
            git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
            tree = sha(git("write-tree").stdout.strip())
            if tree == git("rev-parse", base + "^{tree}").stdout.strip():
                print(f"Already synchronized: {source} {head}")
                return
            commit = sha(git("commit-tree", tree, "-p", base, "-m",
                             f"Sync {source} at {head[:12]} ({fn})").stdout.strip())
            if git("push", dest_url, f"{commit}:{ref}", check=False).returncode == 0:
                print(f"Archived {source} {head} via {commit}")
                return
        raise RuntimeError("Destination changed or push failed on every retry")


if __name__ == "__main__":
    # gh supplies short-lived job credentials to HTTPS Git; never place the token in a URL.
    os.environ["GIT_TERMINAL_PROMPT"] = "0"
    os.environ["GIT_CONFIG_COUNT"] = "1"
    os.environ["GIT_CONFIG_KEY_0"] = "credential.https://github.com.helper"
    os.environ["GIT_CONFIG_VALUE_0"] = "!gh auth git-credential"
    synchronize(os.environ["SYNC_SOURCE"], os.environ["SYNC_RUN"])
