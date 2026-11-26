"""Set up a computer once (/paper:setup): check, Python environment for PDFs, portable Node, server probe.

Nothing is installed globally. Everything goes into the plugin's data folder (survives plugin updates):
  <data>/python  the plugin's own Python (python-build-standalone, fixed version; scripts/setup_python.sh, POSIX sh)
  <data>/.venv   Python environment with pypdfium2 (fixed version), built on the Python run.sh finds
  <data>/node    portable Node.js in a fixed version, only if no suitable Node is installed
  <data>/tex     Tectonic and Biber for the PDF export, only if no TeX installation with latexmk and biber exists
Every download is named to the user by the skill before it runs.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional

from . import mcp_client, net, profiles
from .common import PLUGIN_ROOT, PaperError, now_iso, plugin_data_dir, save_json
from .i18n import t
from .init_project import MIN_PYTHON

# Reading PDFs: pypdfium2 (PDFium, BSD-3/Apache-2.0). 5.9.0 is the newest release whose macOS packages run from
# macOS 11 on; later ones need macOS 12 or 13.
PDF_READER = "pypdfium2==5.9.0"
PDF_READER_VERSION = "import pypdfium2; print(pypdfium2.version.PYPDFIUM_INFO)"
NODE_DIST = "https://nodejs.org/dist"
# Portable Node in a fixed version. Checksums from the release's SHASUMS256.txt (taken over on 24.10.2026); the
# download is compared against these, not against a list fetched at install time.
NODE_VERSION = "v24.21.0"
NODE_SHA256 = {
    "darwin-arm64": "bed7eea5325e1108f32ce5228ddd6a5f0f08a499ee42aa7442aea583702f6057",
    "darwin-x64": "1462cb3b3046b815cf8ea436d3da450ec1a9f11dac7e5a46b0ada5305d7e8097",
    "linux-x64": "6e1db87ef58b8819e5d5402eff1536491b18edd8eb7bee5ef7897876e88dc5ff",
    "linux-arm64": "724282c3b43aec998aa9527380465b45d229e021b58035f5f4f63095eabfe5d5",
}
SETUP_PYTHON = PLUGIN_ROOT / "scripts" / "setup_python.sh"
START_SCRIPT = PLUGIN_ROOT / "scripts" / "start_scholar_mcp.sh"
BUNDLE_DIR = PLUGIN_ROOT / "vendor" / "scholar-mcp"
MAX_NODE_BYTES = 120 * 1024 * 1024

# Word export: Pandoc as a Python package with the program inside (about 25 MB from PyPI)
PANDOC = "pypandoc_binary==1.17"
# Every Python package with all its dependencies in a fixed version and with the checksums of its files on PyPI
# (written by tools/pin_requirements.py; earlier: dependencies came in their newest version, unchecked).
REQUIREMENTS = PLUGIN_ROOT / "scripts" / "requirements"


def _pip_install(py, group: str):
    return subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "--quiet",
                           "--require-hashes", "--only-binary=:all:", "-r", str(REQUIREMENTS / f"{group}.txt")],
                          capture_output=True, text=True)

# PDF export without own TeX installation. Tectonic's default bundle is TeX Live 2022 with biblatex 3.17, which
# needs exactly Biber 2.17. Neither project publishes checksums next to the downloads, so they are fixed here
# (Tectonic: equal to the digests GitHub shows for the release assets; Biber: checked against the MD5 values of
# SourceForge when they were taken over). Biber for macOS is a universal binary that only starts once cut to one
# architecture (thin_macho).
TECTONIC_URL = "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.17.0/"
BIBER_URL = "https://downloads.sourceforge.net/project/biblatex-biber/biblatex-biber/2.17/binaries/"
PDF_TOOLS = {
    ("Darwin", "arm64"): {
        "tectonic": ("tectonic-0.17.0-aarch64-apple-darwin.tar.gz",
                     "a3f1cac7c5678f01661a92212f58480ae3b0634115d880dbc59e2953ded45667"),
        "biber": ("MacOS/biber-darwin_universal.tar.gz",
                  "182e1efa074d8a2a23a8893f2a22440d4e463cce55e4ed02076ac4c0ee0614b2")},
    ("Darwin", "x86_64"): {
        "tectonic": ("tectonic-0.17.0-x86_64-apple-darwin.tar.gz",
                     "7c90ef5b6ddb1eb1937e4337add5237b79338e4b9676459fa91187d24d6cdf80"),
        "biber": ("MacOS/biber-darwin_universal.tar.gz",
                  "182e1efa074d8a2a23a8893f2a22440d4e463cce55e4ed02076ac4c0ee0614b2")},
    ("Linux", "x86_64"): {
        "tectonic": ("tectonic-0.17.0-x86_64-unknown-linux-gnu.tar.gz",
                     "1a715688baf591e650c8aeb160ae934e181685eecbb38b317de30b269ac5d606"),
        "biber": ("Linux/biber-linux_x86_64.tar.gz",
                  "129d2e0332a57e985ffa253e5e9fbd28ef99af5a068d1b141145211969aa8999")},
}
MAX_TOOL_BYTES = 150 * 1024 * 1024
MACHO_CPU = {"arm64": 0x0100000C, "x86_64": 0x01000007}


def data_dir() -> Path:
    data = plugin_data_dir()
    if data is None:
        raise PaperError(t("err.no_data_dir"))
    return data


def venv_python() -> Optional[Path]:
    """Python of the plugin environment: PAPER_VENV_PYTHON or <data folder>/.venv/bin/python."""
    candidates = [os.environ.get("PAPER_VENV_PYTHON", "")]
    data = plugin_data_dir()
    if data:
        candidates.append(str(data / ".venv" / "bin" / "python"))
    for cand in candidates:
        if cand and Path(cand).is_file() and os.access(cand, os.X_OK):
            return Path(cand)
    return None


def find_node() -> Optional[str]:
    """The Node that the start script would use (same search order), or None."""
    env = dict(os.environ)
    data = plugin_data_dir()
    if data:
        env.setdefault("CLAUDE_PLUGIN_DATA", str(data))
    try:
        r = subprocess.run(["sh", str(START_SCRIPT), "--which"], capture_output=True, text=True, env=env, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def _version_of(cmd: List[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _data_packages(py: Optional[Path]) -> bool:
    if py is None:
        return False
    return subprocess.run([str(py), "-c", "import pandas, statsmodels, matplotlib, openpyxl"],
                          capture_output=True).returncode == 0


def own_python() -> Dict[str, str]:
    """The plugin's own Python (paper setup python): {"path", "version"} or {} if not installed."""
    data = plugin_data_dir()
    if data is None or not (data / "python" / "bin" / "python3").is_file():
        return {}
    try:
        info = json.loads((data / "python.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    return {"path": str(data / "python" / "bin" / "python3"), "version": str(info.get("version", ""))}


def install_python(force: bool = False) -> int:
    """Runs scripts/setup_python.sh (the same as 'paper setup python' without Python). Returns its exit code."""
    env = dict(os.environ)
    data = plugin_data_dir()
    if data is not None:
        env["PAPER_DATA_DIR"] = str(data)
    return subprocess.run(["sh", str(SETUP_PYTHON)] + (["--force"] if force else []), env=env).returncode


# The section "Requirements" of the README: what a user installs by hand when they choose "install nothing" in
# /paper:setup. One place only: before the launch it points to the public repository (see the launch notes).
REQUIREMENTS_URL = {"en": "https://github.com/Luqqua/academic-research-and-writing-assistant#requirements",
                    "de": "https://github.com/Luqqua/academic-research-and-writing-assistant/blob/main/README.de.md#voraussetzungen"}


def requirements_url(language: str) -> str:
    return REQUIREMENTS_URL.get(language, REQUIREMENTS_URL["en"])


def check() -> Dict[str, object]:
    """State of everything /paper:setup takes care of: raw values and the components (see components())."""
    data = plugin_data_dir()
    node = find_node()
    py = venv_python()
    pdf_reader = _version_of([str(py), "-c", PDF_READER_VERSION]) if py else ""
    # PyMuPDF (AGPL) from versions before 1.0.0-rc.2 stays until the PDF environment is set up again
    old_pdf = bool(py) and subprocess.run(
        [str(py), "-I", "-c", "import importlib.util as u, sys; sys.exit(0 if u.find_spec('fitz') or u.find_spec('pymupdf') else 1)"],
        capture_output=True).returncode == 0
    bundle = (BUNDLE_DIR / "VERSION").read_text(encoding="utf-8").strip() if (BUNDLE_DIR / "VERSION").is_file() else ""
    info = {
        "python": platform.python_version(), "python_ok": sys.version_info >= MIN_PYTHON,
        "python_path": sys.executable, "python_own": own_python(),
        "node": node, "node_version": _version_of([node, "--version"]) if node else "",
        "scholar_mcp": bundle, "data_folder": str(data) if data else None,
        "venv": str(py) if py else None, "pdf_reader": pdf_reader, "old_pdf_library": old_pdf,
        "data_packages": _data_packages(py),
        "pandoc": pandoc_version(), "pdf": pdf_engine(),
    }
    info["components"] = components(info)
    info["todo"] = [c["id"] for c in info["components"] if c["recommended"] and not c["installed"]]
    from .i18n import language
    info["requirements_url"] = requirements_url(language())
    return info


def search_keys() -> Dict[str, object]:
    """Whether the OpenAlex key reached this session and whether OpenAlex accepts it (one free request; the key
    itself is never shown). Earlier: the key never reached the search server and nobody could tell."""
    from . import net, registry
    key = registry.openalex_key()
    out: Dict[str, object] = {"openalex_key": bool(key), "openalex_accepted": None, "openalex_code": None}
    if key:
        resp = net.request(f"{registry.OPENALEX}/rate-limit?" + urllib.parse.urlencode({"api_key": key}), cache=False,
                           timeout=15)
        out["openalex_code"] = resp.code
        out["openalex_accepted"] = True if resp.ok else (False if resp.code in (401, 403) else None)
    out["core_key"] = bool(os.environ.get("PAPER_CORE_KEY") or os.environ.get("PAPER_CORE_KEY_SET") == "1")
    return out


def key_lines(keys: Dict[str, object]) -> List[str]:
    if not keys["openalex_key"]:
        return ["• " + t("setup.key.openalex_missing")]
    if keys["openalex_accepted"] is True:
        return ["✓ " + t("setup.key.openalex_ok")]
    if keys["openalex_accepted"] is False:
        return ["• " + t("setup.key.openalex_refused", code=keys["openalex_code"])]
    return ["○ " + t("setup.key.openalex_unknown")]


# ---------------------------------------------------------------- the guided setup (/paper:setup)

# In the order they are installed: the PDF environment (.venv) is built on the own Python if it is there, and the
# Word export and the statistics packages go into that .venv.
COMPONENTS = ("python", "pdf", "node", "word", "pdf_export", "data")
RECOMMENDED = ("python", "pdf", "node", "word", "pdf_export")      # all except the own analyses (beta)


def components(info: Dict[str, object]) -> List[Dict[str, object]]:
    """Each component with what it is, its size, source and purpose (all in plain words) and whether it is there."""
    present = {
        "python": (bool(info["python_own"]), t("setup.state.python_system", version=info["python"])
                   if info["python_ok"] and not info["python_own"] else ""),
        "pdf": (bool(info["pdf_reader"]) and not info.get("old_pdf_library"),
                t("setup.state.old_pdf_library") if info.get("old_pdf_library") else ""),
        "node": (bool(info["node"]), ""),
        "word": (bool(info["pandoc"]), ""),
        "pdf_export": (bool(info["pdf"]), t(f"setup.pdf_engine.{info['pdf']}") if info["pdf"] else ""),
        "data": (bool(info["data_packages"]), ""),
    }
    out = []
    for cid in COMPONENTS:
        installed, note = present[cid]
        out.append({"id": cid, "label": t(f"setup.c.{cid}.label"), "purpose": t(f"setup.c.{cid}.purpose"),
                    "size": t(f"setup.c.{cid}.size"), "source": t(f"setup.c.{cid}.source"),
                    "installed": installed, "recommended": cid in RECOMMENDED,
                    "state": t("setup.state.installed") if installed else (note or t("setup.state.missing"))})
    return out


def install(ids: List[str], progress=print) -> Dict[str, object]:
    """Installs the chosen components in a fixed order. A failed one does not stop the others; each result says
    what to do. Only after the user's consent (the skill asks per component)."""
    unknown = [i for i in ids if i not in COMPONENTS]
    if unknown:
        raise PaperError(t("err.setup_component", items=", ".join(unknown), allowed=", ".join(COMPONENTS)))
    results = []
    for cid in [c for c in COMPONENTS if c in ids]:
        label = t(f"setup.c.{cid}.label")
        try:
            if cid == "python":
                if install_python() != 0:
                    raise PaperError(t("setup.python_failed"))
            elif cid == "pdf":
                create_venv(progress)
            elif cid == "node":
                if find_node():
                    results.append({"id": cid, "label": label, "result": "present"})
                    continue
                install_node(progress)
            elif cid == "word":
                if venv_python() is None:
                    create_venv(progress)
                install_pandoc(progress)
            elif cid == "pdf_export":
                if pdf_engine():
                    results.append({"id": cid, "label": label, "result": "present"})
                    continue
                install_pdf_tools(progress)
            elif cid == "data":
                if venv_python() is None:
                    create_venv(progress)
                install_data_packages(progress)
            results.append({"id": cid, "label": label, "result": "done"})
        except (PaperError, OSError, subprocess.CalledProcessError) as exc:
            results.append({"id": cid, "label": label, "result": "failed", "error": str(exc)})
    return {"results": results, "reload_servers": any(r["id"] == "node" and r["result"] == "done" for r in results)}


# ---------------------------------------------------------------- Python environment

def create_venv(progress=print) -> Dict[str, str]:
    """<data>/.venv with pypdfium2 in a fixed version (download from PyPI, about 4 MB)."""
    target = data_dir() / ".venv"
    if not (target / "bin" / "python").is_file():
        progress(t("setup.venv_create", path=target))
        base = own_python().get("path") or sys.executable          # the own Python once it is there (E4)
        subprocess.run([base, "-m", "venv", str(target)], check=True)
    py = target / "bin" / "python"
    progress(t("setup.venv_install", package=PDF_READER))
    r = _pip_install(py, "pdf")
    if r.returncode != 0:
        raise PaperError(t("err.pip_failed", details=(r.stderr or r.stdout).strip()[-600:]))
    version = _version_of([str(py), "-c", PDF_READER_VERSION])
    if not version:
        raise PaperError(t("err.pdf_reader_missing"))
    # PyMuPDF (AGPL), which versions before 1.0.0-rc.2 installed here, is no longer used
    subprocess.run([str(py), "-m", "pip", "uninstall", "--disable-pip-version-check", "--quiet", "--yes", "pymupdf"],
                   capture_output=True, text=True)
    return {"venv": str(target), "pdf_reader": version}


def install_data_packages(progress=print) -> Dict[str, object]:
    """Packages of the data module (about 330 MB with numpy and scipy) into the same .venv. Only after consent."""
    from .data import PACKAGES
    py = venv_python()
    if py is None:
        raise PaperError(t("err.data_no_venv"))
    progress(t("setup.data_install", packages=", ".join(PACKAGES)))
    r = _pip_install(py, "data")
    if r.returncode != 0:
        raise PaperError(t("err.pip_failed", details=(r.stderr or r.stdout).strip()[-600:]))
    return {"packages": list(PACKAGES)}


# ---------------------------------------------------------------- portable Node

def node_platform() -> str:
    system = {"Darwin": "darwin", "Linux": "linux"}.get(platform.system())
    machine = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "AMD64": "x64"}.get(platform.machine())
    if not system or not machine:
        raise PaperError(t("err.node_platform", system=platform.system(), machine=platform.machine()))
    return f"{system}-{machine}"


def _safe_extract(archive: Path, target: Path) -> None:
    with tarfile.open(archive) as tar:
        root = target.resolve()
        for member in tar.getmembers():
            dest = (target / member.name).resolve()
            if not str(dest).startswith(str(root) + os.sep) and dest != root:
                raise PaperError(t("err.archive_path", name=member.name))
            if member.issym() or member.islnk():
                link = (dest.parent / member.linkname).resolve()
                if not str(link).startswith(str(root) + os.sep):
                    raise PaperError(t("err.archive_path", name=member.name))
        if hasattr(tarfile, "data_filter"):
            tar.extractall(target, filter="data")
        else:
            tar.extractall(target)                                  # paths checked above


def install_node(progress=print) -> Dict[str, str]:
    """Download Node.js NODE_VERSION from nodejs.org into <data>/node, checked against the fixed NODE_SHA256."""
    version = NODE_VERSION
    plat = node_platform()
    name = f"node-{version}-{plat}.tar.gz"
    expected = NODE_SHA256.get(plat)
    if not expected:
        raise PaperError(t("err.node_platform", system=platform.system(), machine=platform.machine()))
    progress(t("setup.node_download", name=name))
    resp = net.request(f"{NODE_DIST}/{version}/{name}", timeout=600, max_bytes=MAX_NODE_BYTES)
    if not resp.ok:
        raise PaperError(t("err.node_download", what=name, msg=resp.message))
    if hashlib.sha256(resp.body).hexdigest() != expected:
        raise PaperError(t("err.node_checksum", name=name))
    data = data_dir()
    data.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(data)) as tmp:
        archive = Path(tmp) / name
        archive.write_bytes(resp.body)
        _safe_extract(archive, Path(tmp) / "x")
        unpacked = Path(tmp) / "x" / name[:-len(".tar.gz")]
        if not (unpacked / "bin" / "node").is_file():
            raise PaperError(t("err.node_download", what=name, msg="bin/node missing"))
        target = data / "node"
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(unpacked), str(target))
    save_json(data / "node.json", {"version": version, "platform": plat, "sha256": expected, "installed": now_iso()})
    return {"node": str(data / "node" / "bin" / "node"), "version": version, "sha256": expected}


# ---------------------------------------------------------------- export tools

def pandoc_path() -> Optional[str]:
    """Pandoc of pypandoc_binary in the plugin's .venv, otherwise one on PATH."""
    py = venv_python()
    if py:
        r = subprocess.run([str(py), "-c", "import pypandoc; print(pypandoc.get_pandoc_path())"],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    return shutil.which("pandoc")


def pandoc_installed() -> bool:
    """Quick look without starting a program (for the panel): pypandoc_binary in the plugin's .venv, or pandoc on PATH."""
    py = venv_python()
    if py and any(py.parent.parent.glob("lib/python*/site-packages/pypandoc_binary*")):
        return True
    return shutil.which("pandoc") is not None


def pandoc_version() -> str:
    path = pandoc_path()
    return _version_of([path, "--version"]).split("\n")[0].replace("pandoc ", "") if path else ""


def install_pandoc(progress=print) -> Dict[str, str]:
    """pypandoc_binary into the plugin's .venv (about 25 MB from PyPI). Only after consent."""
    py = venv_python()
    if py is None:
        raise PaperError(t("err.data_no_venv"))
    progress(t("setup.venv_install", package=PANDOC))
    r = _pip_install(py, "word")
    if r.returncode != 0:
        raise PaperError(t("err.pip_failed", details=(r.stderr or r.stdout).strip()[-600:]))
    return {"pandoc": pandoc_version()}


def tex_dir() -> Path:
    return data_dir() / "tex"


def pdf_engine() -> Optional[str]:
    """'latexmk' (own TeX installation with biber), 'tectonic' (installed by the plugin) or None."""
    if shutil.which("latexmk") and shutil.which("biber"):
        return "latexmk"
    data = plugin_data_dir()
    if data and (data / "tex" / "bin" / "tectonic").is_file() and (data / "tex" / "bin" / "tectonic-biber").is_file():
        return "tectonic"
    return None


def pdf_tools_for(system: Optional[str] = None, machine: Optional[str] = None) -> Optional[dict]:
    machine = machine or platform.machine()
    machine = {"aarch64": "arm64", "amd64": "x86_64", "AMD64": "x86_64"}.get(machine, machine)
    return PDF_TOOLS.get((system or platform.system(), machine))


def thin_macho(data: bytes, arch: str) -> bytes:
    """One architecture of a macOS universal binary (what 'lipo -thin' does); other files unchanged."""
    if len(data) < 8:
        return data
    magic, count = struct.unpack(">II", data[:8])
    if magic not in (0xCAFEBABE, 0xCAFEBABF) or count > 16:      # not universal (0xCAFEBABE with many: Java class)
        return data
    wide = magic == 0xCAFEBABF
    size = 32 if wide else 20
    for i in range(count):
        entry = data[8 + i * size: 8 + (i + 1) * size]
        if wide:
            cpu, _, offset, length, _, _ = struct.unpack(">iiQQII", entry)
        else:
            cpu, _, offset, length, _ = struct.unpack(">iiIII", entry)
        if cpu == MACHO_CPU[arch]:
            return data[offset:offset + length]
    raise PaperError(t("err.tool_arch", arch=arch))


def _download_checked(url: str, expected: str, progress) -> bytes:
    progress(t("setup.tool_download", url=url))
    resp = net.request(url, timeout=900, max_bytes=MAX_TOOL_BYTES)
    if not resp.ok:
        raise PaperError(t("err.tool_download", url=url, msg=resp.message))
    if hashlib.sha256(resp.body).hexdigest() != expected:
        raise PaperError(t("err.tool_checksum", url=url))
    return resp.body


def _single_file(archive_bytes: bytes, name: str, member: str) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / name
        archive.write_bytes(archive_bytes)
        _safe_extract(archive, Path(tmp) / "x")
        found = [p for p in (Path(tmp) / "x").rglob(member) if p.is_file()]
        if len(found) != 1:
            raise PaperError(t("err.tool_download", url=name, msg=f"{member} missing"))
        return found[0].read_bytes()


def install_pdf_tools(progress=print) -> Dict[str, str]:
    """Tectonic 0.17.0 and Biber 2.17 into <data>/tex/bin (checksums fixed above). Only after consent."""
    tools = pdf_tools_for()
    if tools is None:
        raise PaperError(t("err.pdf_platform", system=platform.system(), machine=platform.machine()))
    tect_name, tect_sha = tools["tectonic"]
    biber_name, biber_sha = tools["biber"]
    tectonic = _single_file(_download_checked(TECTONIC_URL + tect_name, tect_sha, progress), tect_name, "tectonic")
    biber = _single_file(_download_checked(BIBER_URL + biber_name, biber_sha, progress),
                         biber_name.split("/")[-1], "biber")
    if platform.system() == "Darwin":
        biber = thin_macho(biber, "arm64" if platform.machine() == "arm64" else "x86_64")
    target = tex_dir() / "bin"
    target.mkdir(parents=True, exist_ok=True)
    for file_name, content in (("tectonic", tectonic), ("tectonic-biber", biber)):
        path = target / file_name
        tmp = path.with_suffix(".part")
        tmp.write_bytes(content)
        tmp.chmod(0o755)
        os.replace(tmp, path)
    save_json(tex_dir() / "tex.json", {"tectonic": tect_name, "tectonic_sha256": tect_sha, "biber": biber_name,
                                       "biber_sha256": biber_sha, "installed": now_iso()})
    return {"tectonic": str(target / "tectonic"), "biber": str(target / "tectonic-biber")}


# ---------------------------------------------------------------- server probe

def server_of(profile: dict) -> str:
    m = re.fullmatch(r"mcp__plugin_paper_([A-Za-z0-9_-]+?)__", profile.get("tool_prefix", ""))
    if not m:
        raise PaperError(t("err.probe_not_bundled", profile=profile.get("name", "?")))
    return m.group(1)


def _search_arguments(schema: dict, query: str, n: int) -> dict:
    props = (schema or {}).get("properties", {})
    args = {"query": query}
    for key in ("num_results", "size", "limit", "max_results"):
        if key in props:
            args[key] = n
            break
    return args


def field_coverage(profile: dict, hits: List[dict]) -> Dict[str, int]:
    """For every field of the profile: in how many hits it has a value."""
    out = {}
    for name, spec in (profile.get("fields") or {}).items():
        if spec is None:
            continue
        out[name] = sum(1 for h in hits if profiles.field_value(h, spec) not in (None, "", []))
    return out


def probe(profile_name: str, query: str = "", n: int = 3, save: Optional[Path] = None) -> Dict[str, object]:
    """Start the server of a bundled profile, compare its tools with the profile, optionally run one search."""
    profile = profiles.load(profile_name)
    server = server_of(profile)
    cfg = mcp_client.server_config(server)
    report: Dict[str, object] = {"profile": profile_name, "server": server}
    with mcp_client.Client(cfg["command"], cfg["args"], cfg["env"], timeout=90) as client:
        info = client.initialize()
        report["server_info"] = info.get("serverInfo", {})
        tools = {tool["name"]: tool for tool in client.tools()}
        known = set(profile.get("tools", {})) | set(profile.get("blocked", []))
        report["tools"] = sorted(tools)
        served = {name for name, spec in profile.get("tools", {}).items() if not spec.get("cli")}
        report["missing_tools"] = sorted(served - set(tools))
        report["unknown_tools"] = sorted(set(tools) - known)
        if query:
            search_tool = next((name for name, spec in profile["tools"].items()
                                if spec.get("role") == "search" and name in tools), None)
            if search_tool is None:
                raise PaperError(t("err.probe_no_search", profile=profile_name))
            args = _search_arguments(tools[search_tool].get("inputSchema", {}), query, n)
            response = client.call(search_tool, args)
            error = profiles.response_error(response)
            hits = profiles.results(response, profile.get("results_path", "")) or []
            report.update(search_tool=search_tool, arguments=args, error=error, hits=len(hits),
                          fields=field_coverage(profile, hits),
                          sample=[profiles.normalize_hit(profile, h) for h in hits[:2]])
            if save:
                save.parent.mkdir(parents=True, exist_ok=True)
                save.write_text(json.dumps(response, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                report["saved"] = str(save)
    return report
