#!/usr/bin/env python3
"""The EasyQC test for Linux, macOS and Windows. Needs Python 3.9 or newer.

    python run_test.py check                 look for EasyQC, the data and the viewers
    python run_test.py run                   all automatic parts, about 20 to 40 minutes
    python run_test.py run --parts viewers --only V_itksnap_1_image,V_mrview_1_image
    python run_test.py report                put everything together in one zip file
    python run_test.py clean                 remove what the test has written into ISYB

The parts of "run": start (how fast EasyQC opens), case (the example of the
article), functions (the other functions that the article names), viewers (the
example modules of the documentation). The guide says more: GUIDE.zh-CN.md.

This folder must lie in the unpacked example data ISYB, version 1.1.0 or newer,
next to BIDS. Everything the test writes has a fixed place:

    ISYB/easyqc_test_<version>/results_<system>/                  results, pictures, logs
    ISYB/easyqc_test_<version>/EasyQC-<version>-results-<system>.zip   this one is sent back
    ISYB/easyqc_demo_auto/                                        the project of the example
    ISYB/HCP_DIR/<subject>/MNINonLinear/Results/rest/*_qc.scene   scenes, as the article says

"clean" removes the last two and the work folders; the results stay. EasyQC runs
with its own data and settings folders: your projects are not touched.
"""
import argparse
import csv
import datetime
import glob
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent
VERSION = json.loads((HERE / "kit.json").read_text("utf-8"))["version"]
SYSTEM = {"Linux": "linux", "Darwin": "mac", "Windows": "windows"}[platform.system()]
OUT = HERE / f"results_{SYSTEM}"
PROGRAMS_FILE = HERE / f"programs_{SYSTEM}.json"
EXAMPLES = DATA / "viewer_examples"
PARTS = ["start", "case", "functions", "viewers"]
# Never looked for: MATLAB takes very long, and the licence of DSI Studio needs a person.
# Put their paths into programs_<system>.json by hand to test them too.
BY_HAND = ("matlab", "dsi_studio")
EASYQC = {
    "linux": ["/usr/bin/easyqc", "/opt/easyqc/EasyQC"],
    "mac": ["/Applications/EasyQC.app/Contents/MacOS/EasyQC",
            "~/Applications/EasyQC.app/Contents/MacOS/EasyQC"],
    "windows": [r"%LOCALAPPDATA%\Programs\EasyQC\EasyQC.exe"],
}
# Where the viewers usually are. The first that exists goes into programs_*.json.
USUAL = {
    "linux": {
        "mricrogl": ["/opt/MRIcroGL/MRIcroGL", "MRIcroGL"],
        "surfice": ["/opt/Surf_Ice/surfice", "surfice"],
        "wb_view": ["wb_view"], "itksnap": ["itksnap"], "mrview": ["mrview"],
        "fsleyes": ["fsleyes"], "freeview": ["freeview"], "opener": ["xdg-open"],
        "browser": ["google-chrome", "firefox", "chromium"],
        "python": ["python3"], "rscript": ["Rscript"],
    },
    "mac": {
        "mricrogl": ["/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL"],
        "surfice": ["/Applications/Surfice/surfice.app/Contents/MacOS/surfice",
                    "/Applications/surfice.app/Contents/MacOS/surfice",
                    "/Applications/Surf_Ice/surfice.app/Contents/MacOS/surfice"],
        "wb_view": ["wb_view", "/Applications/workbench/bin_macosxub/wb_view",
                    "/Applications/workbench/bin_macosx64/wb_view"],
        "itksnap": ["/Applications/ITK-SNAP.app/Contents/MacOS/ITK-SNAP"],
        "mrview": ["mrview", "/Applications/mrtrix3/bin/mrview"], "fsleyes": ["fsleyes"],
        "freeview": ["freeview", "/Applications/freesurfer/*/bin/freeview"],
        "opener": ["/usr/bin/open"],
        "browser": ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                    "/Applications/Firefox.app/Contents/MacOS/firefox"],
        "python": ["python3"], "rscript": ["Rscript"],
    },
    "windows": {
        "mricrogl": [r"C:\MRIcroGL\MRIcroGL.exe"],
        "surfice": [r"C:\Surf_Ice\surfice.exe"],
        "wb_view": [r"C:\workbench\bin_windows64\wb_view.exe"],
        "itksnap": [r"C:\Program Files\ITK-SNAP 4.6\bin\ITK-SNAP.exe",
                    r"C:\Program Files\ITK-SNAP 4.4\bin\ITK-SNAP.exe"],
        "mrview": [r"C:\msys64\mingw64\bin\mrview.exe", r"C:\mrtrix3\bin\mrview.exe"],
        "fsleyes": ["wsl:fsleyes"], "freeview": ["wsl:freeview"],
        "opener": ["explorer"],
        "browser": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"],
        "python": ["python"], "rscript": ["Rscript", r"C:\Program Files\R\*\bin\Rscript.exe"],
    },
}
QUIET = {"creationflags": 0x08000000} if os.name == "nt" else {}


def ask(command, seconds=60, **more):
    """The output of a command, or "" when it does not run."""
    try:
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL, timeout=seconds, **QUIET, **more)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.decode("utf-8", "replace").strip()


def read(file, otherwise=None):
    return json.loads(file.read_text("utf-8")) if file.exists() else otherwise


def write(file, value):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", "utf-8")


# ---- the programs ------------------------------------------------------------

def in_wsl(name):
    return "/" in ask(["wsl.exe", "--", "bash", "-lic", f"command -v {name}"], 90)


def find(candidates):
    """The first candidate that exists; a * stands for any folder name."""
    for one in candidates:
        if "*" in one:
            one = max(glob.glob(one), default="")
        if one.startswith("wsl:"):
            if in_wsl(one[4:]):
                return one
        elif one and shutil.which(os.path.expanduser(one)):
            return shutil.which(os.path.expanduser(one))
    return ""


def version_of(name, path):
    """What the program or its package says; "" when it says nothing."""
    if not path or name == "opener":
        return ""
    if name == "matlab":
        return (re.search(r"R20\d\d[ab]", os.path.realpath(path)) or [""])[0]
    if name in ("python", "rscript"):
        found = re.search(r"\d+\.\d+\.\d+", ask([path, "--version"]))
        return found[0] if found else ""
    if path.startswith("wsl:"):
        text = ask(["wsl.exe", "--", "bash", "-lic", f"{path[4:]} --version"], 90)
    elif SYSTEM == "windows" and name != "mrview":
        quoted = path.replace("'", "''")
        text = ask(["powershell", "-NoProfile", "-Command",
                    f"(Get-Item '{quoted}').VersionInfo.ProductVersion"])
    elif SYSTEM == "mac" and ".app/" in path:
        plist = path.split(".app/")[0] + ".app/Contents/Info.plist"
        text = ask(["/usr/bin/plutil", "-extract", "CFBundleShortVersionString", "raw", plist])
    elif name == "wb_view":
        text = ask([str(Path(path).with_name("wb_command")), "-version"])
    elif name in ("mrview", "fsleyes", "freeview", "itksnap", "browser"):
        text = ask([path, "--version"])
        if name == "fsleyes":  # a warning with the path of FSL, and so with its version, may come first
            text = text[text.lower().find("version") + 1:]
    else:
        text = ""
    found = re.search(r"\d+\.\d+(\.\d+)*[\w.-]*", text)
    return found[0] if found else ""


def find_easyqc(given):
    if given:
        return given
    for one in EASYQC[SYSTEM]:
        path = os.path.expandvars(os.path.expanduser(one))
        if os.path.exists(path):
            return [path]
    sys.exit("EasyQC is not installed in its usual place. Say where it is: --app PATH")


def easyqc_version(app):
    found = re.findall(r"^v?(\d+\.\d+\.\d+\S*)$", ask([*app, "--version"], 120), re.M)
    return found[-1] if found else ""


def computer():
    info = {"system": platform.platform(), "machine": platform.machine()}
    if SYSTEM == "linux":
        info["system"] = next((line.split("=", 1)[1].strip().strip('"') for line in open("/etc/os-release")
                               if line.startswith("PRETTY_NAME")), info["system"])
        info["processor"] = next((line.split(":", 1)[1].strip() for line in open("/proc/cpuinfo")
                                  if line.startswith("model name")), "")
        info["memory_gb"] = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30)
        info["graphics"] = "; ".join(re.findall(r"(?:VGA|3D|Display).*?: (.*)", ask(["lspci"])))
        info["desktop"] = f"{os.environ.get('XDG_CURRENT_DESKTOP', '?')} ({os.environ.get('XDG_SESSION_TYPE', '?')})"
    elif SYSTEM == "mac":
        info["system"] = "macOS " + platform.mac_ver()[0]
        info["processor"] = ask(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"])
        info["memory_gb"] = round(int(ask(["/usr/sbin/sysctl", "-n", "hw.memsize"]) or 0) / 2**30)
        info["graphics"] = "; ".join(re.findall(r"Chipset Model: (.*)", ask(["/usr/sbin/system_profiler", "SPDisplaysDataType"])))
    else:
        script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
                  "$o=Get-CimInstance Win32_OperatingSystem;"
                  "@{system=$o.Caption+' '+$o.Version;processor=(Get-CimInstance Win32_Processor)[0].Name;"
                  "memory_gb=[int]($o.TotalVisibleMemorySize/1MB);"
                  "graphics=((Get-CimInstance Win32_VideoController).Name -join '; ')}|ConvertTo-Json")
        try:
            info.update(json.loads(ask(["powershell", "-NoProfile", "-Command", script])))
        except ValueError:
            pass
    return info


def allowed_on_mac():
    """macOS lets a program see and move other programs' windows only if allowed."""
    import ctypes
    graphics = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    services = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    graphics.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
    services.AXIsProcessTrusted.restype = ctypes.c_bool
    return graphics.CGPreflightScreenCaptureAccess(), services.AXIsProcessTrusted()


def check(args):
    app = find_easyqc(args.app)
    version = easyqc_version(app)
    print("EasyQC   ", version or "does not answer", *app)
    good = version == VERSION
    if not good:
        print(f"           WRONG VERSION: this kit belongs to EasyQC {VERSION}")
    if " " in str(DATA) or not str(DATA).isascii():
        print("data      MOVE IT: the path must have no space and no Chinese characters:", DATA)
        good = False
    for name in ("BIDS", "SUBJECTS_DIR", "HCP_DIR", "CCS_DIR", "SFC", "surfmodels", "viewer_examples"):
        there = (DATA / name).is_dir()
        good &= there
        print("data     ", "found  " if there else "MISSING", DATA / name)
        if name == "viewer_examples" and not there:
            print("          the example data is older than 1.1.0; get it again:"
                  " https://github.com/chongjing-luo/easyqc-isyb/releases/latest")
    known = read(PROGRAMS_FILE, {})
    for name in BY_HAND:
        known.setdefault(name, {"path": "", "version": ""})
    for name, candidates in {**USUAL[SYSTEM], **{name: [] for name in BY_HAND}}.items():
        entry = known.get(name) or {}
        path = entry.get("path") or find(candidates)
        known[name] = {"path": path, "version": entry.get("version") or version_of(name, path)}
        missing = "by hand" if name in BY_HAND else "MISSING"
        print("viewer   ", "found  " if path else missing, f"{name:10}", path, known[name]["version"])
    write(PROGRAMS_FILE, known)
    if SYSTEM == "mac":
        see, move = allowed_on_mac()
        print("pictures ", "allowed" if see else "NOT ALLOWED: System Settings > Privacy & Security > Screen & System Audio Recording > your terminal; then restart the terminal")
        print("windows  ", "allowed" if move else "NOT ALLOWED: System Settings > Privacy & Security > Accessibility > your terminal")
        good &= see
    if SYSTEM == "linux" and not shutil.which("wmctrl"):
        print("windows   MISSING wmctrl (sudo apt install wmctrl): some viewers keep their own window size")
    print(f"\nPaths and versions are in {PROGRAMS_FILE.name}. Correct them there if needed; fill in versions that are empty.")
    print("Viewers without a path are skipped.")
    return 0 if good else 1


# ---- running ---------------------------------------------------------------------

def surroundings(state):
    """The environment EasyQC runs in: its own folders, nothing of the user's EasyQC."""
    env = dict(os.environ)
    env.update(EASYQC_DATA_ROOT=str(state / "data"), EASYQC_SETTINGS_DIR=str(state / "settings"),
               EASYQC_LOG_DIR=str(state / "logs"))
    for name in ("data", "settings", "logs"):
        (state / name).mkdir(parents=True, exist_ok=True)
    if SYSTEM == "windows":
        env.setdefault("HOME", os.path.expanduser("~"))  # mrview does not start without it
    env["EASYQC_TEST_VALUE"] = "from the terminal"  # step F11 looks whether it arrives
    return env


def measure_starts(app, times=5):
    """Seconds from the start of the program until its window has been drawn."""
    script = HERE / "start_time.py"
    seconds = []
    with tempfile.TemporaryDirectory(prefix="easyqc_test_") as folder:
        state = Path(folder).resolve()
        env = surroundings(state)
        for number in range(times):
            answer = state / f"{number}.txt"
            started = time.time()
            subprocess.run([*app, "--script", str(script), str(answer)], env=env, timeout=300,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if not answer.exists():
                sys.exit("EasyQC did not run the script. It must be 1.5.0 or newer.")
            seconds.append(round(float(answer.read_text()) - started, 2))
            print(f"start {number + 1}: {seconds[-1]} s", flush=True)
            time.sleep(1)
    return seconds


def settings_for(args, programs, work):
    """What inside.py needs to know."""
    here = {name: entry["path"] for name, entry in programs.items() if entry.get("path")}
    for name in ("wb_view", "freeview"):
        # The commands of the article call these by name, as in a terminal.
        if here.get(name) and SYSTEM != "windows" and not shutil.which(name):
            os.environ["PATH"] = str(Path(here[name]).parent) + os.pathsep + os.environ["PATH"]
            print(f"note: {name} is not in the PATH of this terminal; its folder is added for this test")
    if SYSTEM == "windows":
        where = ask(["wsl.exe", "wslpath", "-a", DATA.as_posix()])
        here["wsl_data_dir"] = where if where.startswith("/") else f"/mnt/{DATA.drive[0].lower()}{DATA.as_posix()[2:]}"
    return {"system": SYSTEM, "data": str(DATA), "files": str(HERE / "files"), "examples": str(EXAMPLES), "out": str(OUT),
            "work": str(work), "programs": here, "parts": args.parts, "only": args.only,
            "language": args.language, "items": args.items, "limit": args.limit}


def run(args):
    app = find_easyqc(args.app)
    programs = read(PROGRAMS_FILE)
    if programs is None:
        sys.exit("Run first: python run_test.py check")
    if SYSTEM == "mac" and not allowed_on_mac()[0]:
        sys.exit("macOS does not allow pictures of other windows yet; see: python run_test.py check")
    (OUT / "pictures").mkdir(parents=True, exist_ok=True)
    results = read(OUT / "results.json", {"steps": {}, "viewers": {}, "case": {}})
    results.update(date=datetime.date.today().isoformat(), easyqc=easyqc_version(app),
                   app=" ".join(app), computer=computer(), programs=programs)
    if "start" in args.parts:
        results["start_seconds"] = measure_starts(app)
        write(OUT / "results.json", results)
    good = True
    for part in [part for part in args.parts if part != "start"]:
        good &= run_part(app, args, programs, results, part)
    make_judgement(results)
    make_report(results)
    print(f"\nNow look at the pictures, fill in {OUT / 'judgement.csv'}, then: python run_test.py report")
    return 0 if good else 1


def run_part(app, args, programs, results, part):
    """One start of EasyQC for each part, so that one part cannot spoil another."""
    # A folder name with a space and Chinese characters on purpose.
    work = OUT / "work 测试"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    args.parts = [part]
    settings = OUT / "settings.json"
    (OUT / "inside.json").unlink(missing_ok=True)
    print(f"\n{part}: EasyQC works by itself now. Please do not touch the mouse or the keyboard.", flush=True)
    with tempfile.TemporaryDirectory(prefix="easyqc_test_") as folder:
        state = Path(folder).resolve()
        write(settings, settings_for(args, programs, work))
        with open(OUT / f"output_{part}.txt", "w", encoding="utf-8", errors="replace") as log:
            code = subprocess.run([*app, "--script", str(HERE / "inside.py"), str(settings)],
                                  env=surroundings(state), stdout=log, stderr=subprocess.STDOUT).returncode
        logs = OUT / f"logs_{part}"
        shutil.rmtree(logs, ignore_errors=True)
        shutil.copytree(state / "logs", logs)
    inside = read(OUT / "inside.json")
    if inside is None:
        print(f"FAIL  EasyQC wrote no results (exit code {code}); see output_{part}.txt and logs_{part}")
        results["steps"][f"part {part}"] = {"id": f"part {part}", "title": "EasyQC ran the part", "result": "fail",
                                            "error": f"no results, exit code {code}"}
        write(OUT / "results.json", results)
        return False
    for step in inside["steps"]:
        results["steps"][step["id"]] = step
        print(f"{step['result'].upper() if step['result'] == 'fail' else step['result']:5} {step['id']:26} {step['title']}  {step.get('error', '')}")
    for kind in ("viewers", "case"):
        results.setdefault(kind, {}).update(inside.get(kind, {}))
    for name in ("screen", "released_package"):
        results[name] = inside[name]
    results["steps"].pop(f"part {part}", None)
    if inside.get("unexpected_questions"):
        results.setdefault("unexpected_questions", {})[part] = inside["unexpected_questions"]
    if not inside.get("finished"):
        print(f"EasyQC ended before the last step (exit code {code}); see output_{part}.txt and logs_{part}")
        results["steps"][f"part {part}"] = {"id": f"part {part}", "title": "EasyQC ran the part to its end",
                                            "result": "fail", "error": f"exit code {code}"}
    write(OUT / "results.json", results)
    (OUT / "inside.json").unlink()
    return inside.get("finished", False) and all(step["result"] == "pass" for step in inside["steps"])


# ---- the report --------------------------------------------------------------------

CASE_SHOWS = {
    "anatprep": "window 1: this person's T1 image (MRIcroGL); window 2: T1 image with mask and outlines (Freeview)",
    "coregistrationHCP": "functional image with the outlines of the surfaces",
    "checkSFC": "both hemispheres; the four maps are listed in the Overlay ToolBox",
}
VERDICT = "result (pass/fail)"


def viewings(results):
    """All viewer runs: the modules of the article first."""
    for name, one in results.get("case", {}).items():
        yield name, {"title": f"Article: {name}", "should_show": CASE_SHOWS[name], **one}
    yield from results.get("viewers", {}).items()


def judged():
    file = OUT / "judgement.csv"
    if not file.exists():
        return {}
    with open(file, encoding="utf-8-sig", newline="") as handle:
        return {row["picture"]: row for row in csv.DictReader(handle)}


def make_judgement(results):
    """A table for whoever looks at the pictures; keeps what is filled in."""
    old, rows = judged(), []
    for _name, one in viewings(results):
        for item in one["runs"]:
            for name in item["pictures"]:
                seen = old.get(name, {})
                rows.append({"picture": name, "item": item["item"], "should_show": one["should_show"],
                             VERDICT: seen.get(VERDICT, ""), "remark": seen.get("remark", "")})
    if rows:
        with open(OUT / "judgement.csv", "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def make_report(results):
    who, screen = results["computer"], results.get("screen") or {}
    package = "packaged program" if results.get("released_package") else "source"
    lines = [f"# EasyQC {results['easyqc']} on {who.get('system')}", "",
             f"- Date: {results['date']}", f"- EasyQC: {results['app']} ({package})",
             f"- Computer: {who.get('processor')}, {who.get('memory_gb')} GB, {who.get('graphics')}, {who.get('machine')}",
             f"- Screen: {screen.get('points')} points, {screen.get('pixels_per_point')} pixels per point, "
             f"{screen.get('screens')} screen(s) {who.get('desktop', '')}"]
    starts = results.get("start_seconds")
    if starts:
        lines.append(f"- EasyQC opens in {starts[0]} s the first time, then in {statistics.median(starts[1:]):.2f} s "
                     f"(median of {len(starts) - 1})")
    order = {part: number for number, part in enumerate("CFVNQp")}
    steps = sorted(results["steps"].values(), key=lambda one: order.get(one["id"][0], 9))
    failed = [one for one in steps if one["result"] != "pass"]
    lines += ["", f"{len(steps) - len(failed)} of {len(steps)} steps passed.", "",
              "## Steps in EasyQC", "", "| Step | What | Article | Result | Remark |", "|---|---|---|---|---|"]
    for one in steps:
        if not one["id"].startswith("V_"):
            remark = one.get("error", "").replace("|", "/").replace("\n", " ")[:300]
            lines.append(f"| {one['id']} | {one['title']} | {one.get('paper', '')} | {one['result']} | {remark} |")
    looks = judged()
    lines += ["", "## Viewers", "", "Seconds from the click until a window appears / until the picture stands still.", "",
              "| Module | Program | Version | First item | Next items | Ended by EasyQC | Picture |",
              "|---|---|---|---|---|---|---|"]
    of_case = {"anatprep": ("mricrogl", "freeview"), "coregistrationHCP": ("wb_view",), "checkSFC": ("wb_view",)}
    for name, one in viewings(results):
        programs = of_case.get(name) or (one.get("program", ""),)
        versions = ", ".join(results["programs"].get(p, {}).get("version", "") or "?" for p in programs)
        shown = [f"{run['window']} / {run['ready']}" for run in one["runs"]] or ["-"]
        verdicts = {(looks.get(p, {}).get(VERDICT) or "not judged").strip() for run in one["runs"] for p in run["pictures"]}
        ended = "NO: " + ", ".join(one["left_running"]) if one["left_running"] else "yes"
        if name in ("folder_open", "picture_open", "webpage_1_open", "webpage_2_window"):
            ended = "handed over to the system"
        lines.append(f"| {one['title']} | {', '.join(programs)} | {versions} | {shown[0]} | {'; '.join(shown[1:])} | "
                     f"{ended} | {', '.join(sorted(verdicts))} |")
    missing = [n for n, entry in results["programs"].items() if not entry.get("path")]
    if missing:
        lines += ["", "Not there, so not tested: " + ", ".join(missing)]
    heading = "## Remarks of the tester"
    file = OUT / "report.md"
    old = file.read_text("utf-8").split(heading, 1) if file.exists() else []
    remarks = old[1].strip() if len(old) == 2 else "(What was unexpected, what had to be done differently.)"
    file.write_text("\n".join([*lines, "", heading, "", remarks, ""]), "utf-8")


def report(_args):
    results = read(OUT / "results.json")
    if results is None:
        sys.exit("Nothing has been run yet.")
    make_report(results)
    unjudged = [name for name, row in judged().items() if not row[VERDICT].strip()]
    if unjudged:
        print(f"{len(unjudged)} pictures are not judged yet in judgement.csv, for example", ", ".join(unjudged[:5]))
    target = HERE / f"EasyQC-{VERSION}-results-{SYSTEM}.zip"
    left_out = ("work 测试",)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as packed:
        for file in sorted(OUT.rglob("*")):
            inside = file.relative_to(OUT)
            if file.is_file() and inside.parts[0] not in left_out:
                packed.write(file, Path(OUT.name) / inside)
    print("Send back:", target)
    print("Then, if you like: python run_test.py clean")
    return 0


def clean(_args):
    """Remove the project, the scenes and the work folder that the test has made."""
    made = [DATA / "easyqc_demo_auto", OUT / "work 测试"]
    made += DATA.glob("HCP_DIR/*/MNINonLinear/Results/*/hcp_qc.scene")
    made += DATA.glob("HCP_DIR/*/MNINonLinear/Results/*/sfc_qc.scene")
    for one in made:
        if one.is_dir():
            shutil.rmtree(one)
        elif one.exists():
            one.unlink()
        else:
            continue
        print("removed", one)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=["check", "run", "report", "clean"])
    parser.add_argument("--app", nargs="+", help="EasyQC, if it is not in its usual place; must be the last option")
    parser.add_argument("--parts", type=lambda t: t.split(","), default=list(PARTS), help="some of: " + ",".join(PARTS))
    parser.add_argument("--only", type=lambda t: t.split(","), default=[], help="only these steps, for example V_mrview_1_image")
    parser.add_argument("--items", type=int, default=2, help="how many items each viewer module opens")
    parser.add_argument("--limit", type=float, default=90, help="longest wait for one viewer, in seconds")
    parser.add_argument("--language", choices=["en", "zh_CN"], default="en", help="language of EasyQC in the pictures")
    args = parser.parse_args()
    if set(args.parts) - set(PARTS):
        parser.error("--parts knows " + ", ".join(PARTS))
    return {"check": check, "run": run, "report": report, "clean": clean}[args.what](args)


if __name__ == "__main__":
    sys.exit(main())
