"""Mac release safety (chunk L): signing, packaging, and bootstrap.sh with fake programs.

bootstrap.sh runs here on Linux (or the Mac runner) with every outside program swapped through
HANDSOFF_TEST_*: a fake GitHub (curl), fake uv that makes a tiny env, a fake verify-source and
tiny fake web.py servers. The real CryptoKit verify-source is tested on the Mac by build.sh
(sign_source.py selftest + checking the real signature).
"""
import base64
import hashlib
import importlib.util
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import urllib.request
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
RELEASE = ROOT / "mac" / "release"
BOOTSTRAP = RELEASE / "bootstrap.sh"

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    HAVE_CRYPTO = True
except ImportError:  # the app's requirements don't include it; signing tests skip
    HAVE_CRYPTO = False


def load(name):
    spec = importlib.util.spec_from_file_location(name, RELEASE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(data):
    return hashlib.sha256(data).hexdigest()


# ---------- signing ----------

@unittest.skipUnless(HAVE_CRYPTO, "needs the cryptography package")
class Signing(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.sign = load("sign_source")
        self.key = Ed25519PrivateKey.generate()
        seed = self.key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                      serialization.NoEncryption())
        self.seed_b64 = base64.b64encode(seed).decode()
        self.pub = self.tmp / "release.pub"
        self.pub.write_text(base64.b64encode(self.sign.raw_public(self.key)).decode() + "\n")
        self.zip = self.tmp / "source.zip"
        self.zip.write_bytes(b"PK fake zip bytes " * 100)

    def run_sign(self, key):
        with mock.patch.dict(os.environ, {"HANDSOFF_SIGNING_KEY": key}), redirect_stdout(io.StringIO()):
            self.sign.sign(self.zip, self.tmp / "source.zip.sig", self.pub)

    def verify(self, data, sig_text):
        public = Ed25519PublicKey.from_public_bytes(base64.b64decode(self.pub.read_text()))
        try:
            public.verify(base64.b64decode(sig_text), data)
            return True
        except Exception:
            return False

    def test_sign_then_verify(self):
        self.run_sign(self.seed_b64)
        sig = (self.tmp / "source.zip.sig").read_text()
        self.assertTrue(self.verify(self.zip.read_bytes(), sig))
        self.assertFalse(self.verify(self.zip.read_bytes() + b"x", sig), "tampered file must fail")
        self.assertFalse(self.verify(self.zip.read_bytes(), ""), "missing signature must fail")

    def test_refuses_missing_wrong_or_mismatched_key(self):
        for bad in ("", "not base64!!", base64.b64encode(b"short").decode()):
            with self.assertRaises(SystemExit):
                self.run_sign(bad)
        other = Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
        with self.assertRaises(SystemExit) as caught:
            self.run_sign(base64.b64encode(other).decode())
        self.assertIn("doesn't match", str(caught.exception))
        self.assertFalse((self.tmp / "source.zip.sig").exists())

    def test_selftest_catches_a_verifier_that_accepts_anything(self):
        good = self.tmp / "verify-good"
        good.write_text(textwrap.dedent(f"""\
            #!{sys.executable}
            import base64, sys
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            try:
                key = Ed25519PublicKey.from_public_bytes(base64.b64decode(sys.argv[1], validate=True))
                data = open(sys.argv[2], "rb").read()
                key.verify(base64.b64decode(open(sys.argv[3]).read().strip(), validate=True), data)
            except Exception:
                sys.exit(1)
            """))
        lazy = self.tmp / "verify-lazy"
        lazy.write_text("#!/bin/sh\nexit 0\n")
        for f in (good, lazy):
            f.chmod(0o755)
        with redirect_stdout(io.StringIO()):
            self.sign.selftest(good, self.zip)
            with self.assertRaises(SystemExit):
                self.sign.selftest(lazy, self.zip)

    def test_make_signing_key_prints_seed_once_and_writes_pub(self):
        maker = load("make_signing_key")
        maker.PUBLIC_KEY = self.tmp / "keys" / "handsoff-ed25519.pub"
        out = io.StringIO()
        with redirect_stdout(out):
            maker.main(["make_signing_key.py"])
        seed = base64.b64decode(out.getvalue().strip().splitlines()[-1])
        derived = Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.assertEqual(base64.b64decode(maker.PUBLIC_KEY.read_text()), derived)
        self.assertNotIn(base64.b64encode(seed).decode(), maker.PUBLIC_KEY.read_text())
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()):
            maker.main(["make_signing_key.py"])  # no silent rotation


class Packaging(unittest.TestCase):
    def test_package_source_runtime_files_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "s.zip"
            subprocess.run([sys.executable, str(RELEASE / "package_source.py"), str(out)],
                           check=True, capture_output=True)
            names = zipfile.ZipFile(out).namelist()
        self.assertTrue(all(n.startswith("handsoff/") for n in names))
        self.assertIn("handsoff/web.py", names)
        self.assertIn("handsoff/requirements.txt", names)
        self.assertFalse([n for n in names if "/test_" in n or n.startswith("handsoff/mac/")
                          or "profiles/" in n or "release_keys" in n or n.endswith(".env")])

    def test_app_icon_ships_in_update_zip(self):
        # Updates never replace the bundle's .icns; the app shows this copy in the Dock instead.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "s.zip"
            subprocess.run([sys.executable, str(RELEASE / "package_source.py"), str(out)],
                           check=True, capture_output=True)
            self.assertIn("handsoff/webapp/app-icon.png", zipfile.ZipFile(out).namelist())
        swift = (RELEASE / "HandsOffApp.swift").read_text()
        self.assertIn('webapp/app-icon.png', swift)
        self.assertIn('NSApp.applicationIconImage', swift)
        self.assertIn('APP_ICON', (ROOT / "mac" / "make_icon.py").read_text())

    def test_app_icon_matches_bundle_icon(self):
        try:
            from PIL import Image, ImageChops
        except ImportError:
            self.skipTest("Pillow not installed")
        small = Image.open(ROOT / "webapp" / "app-icon.png").convert("RGBA")
        self.assertEqual(small.size, (512, 512))
        big = Image.open(ROOT / "mac" / "icon.png").convert("RGBA").resize((512, 512), Image.LANCZOS)
        diff = ImageChops.difference(small, big).getbbox()
        if diff:
            stat = max(ImageChops.difference(small, big).getextrema(), key=lambda e: e[1])[1]
            self.assertLess(stat, 8, "webapp/app-icon.png is stale: run python mac/make_icon.py")

    def test_requirements_pinned(self):
        lines = [l.strip() for l in (ROOT / "requirements.txt").read_text().splitlines()]
        reqs = [l for l in lines if l and not l.startswith("#")]
        self.assertTrue(reqs)
        for line in reqs:
            self.assertRegex(line, r"^[A-Za-z0-9_.-]+==[0-9][0-9A-Za-z.]*$")

    def test_publish_order_sig_zip_sha(self):
        assets = list(load("publish_release").ASSETS)
        self.assertIn("handsoff-source.zip.sig", assets)
        self.assertLess(assets.index("handsoff-source.zip.sig"), assets.index("handsoff-source.zip"))
        self.assertLess(assets.index("handsoff-source.zip"), assets.index("handsoff-source.sha256"))

    def test_app_strips_test_overrides(self):
        swift = (RELEASE / "HandsOffApp.swift").read_text()
        self.assertIn('hasPrefix("HANDSOFF_TEST_")', swift)
        self.assertNotIn(".onDisappear", swift)
        self.assertIn("NSApplicationDelegateAdaptor", swift)


# ---------- bootstrap.sh with fakes ----------

FAKE_WEB = '''\
import json, os, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
MODE = "{mode}"  # build {build}
port = int(sys.argv[sys.argv.index("--port") + 1])
assert "--no-open" in sys.argv
if MODE == "crash":
    print("fake web.py crashed on import", flush=True)
    sys.exit(3)
if MODE == "hang":
    time.sleep(600)

class H(BaseHTTPRequestHandler):
    server_version = "HandsOff"
    def do_GET(self):
        if self.path == "/api/ping" and MODE != "legacy":
            body = json.dumps({{"app": "HandsOff", "version": os.environ.get("HANDSOFF_VERSION"),
                               "busy": 0, "pid": os.getpid(),
                               "log": os.environ.get("HANDSOFF_LOG_DIR"),
                               "gmail": os.environ.get("HANDSOFF_GOOGLE_CLIENT_SECRET")}}).encode()
            self.send_response(200)
        elif self.path == "/":
            body = b"ok"
            self.send_response(200)
        else:
            body = b"no"
            self.send_response(403)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass

print("fake web.py up", flush=True)
if MODE in ("restart", "restart_nofile"):  # R3: first start asks for a restart after it is up
    import threading
    support = os.environ["HANDSOFF_SUPPORT_DIR"]
    with open(os.path.join(support, "starts.log"), "a") as f:
        f.write("start\\n")
    def ask():
        time.sleep(1.5)
        marker = os.path.join(support, "asked-once")
        if os.path.exists(marker):
            return
        open(marker, "w").write("1")
        if MODE == "restart":
            open(os.path.join(support, "restart-request"), "w").write("1\\n")
        os._exit(75)
    threading.Thread(target=ask, daemon=True).start()
class S(HTTPServer):
    def server_bind(self):  # skip HTTPServer's reverse DNS lookup: it can stall 30 s or more on CI Macs
        import socketserver
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]
S(("127.0.0.1", port), H).serve_forever()
'''


def make_zip(mode="good", build=0, requirements="pyyaml==6.0.3\n"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("handsoff/web.py", FAKE_WEB.format(mode=mode, build=build))
        z.writestr("handsoff/requirements.txt", requirements)
    return buf.getvalue()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class BootstrapBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.support, self.res, self.rel, self.bin = (self.tmp / d for d in ("support", "res", "release", "bin"))
        for d in (self.res, self.rel, self.bin):
            d.mkdir()
        self.calls = self.tmp / "calls.log"
        self.calls.touch()
        self.port = free_port()
        self.procs = []
        self.write_fakes()
        bundled = make_zip(build=100)
        (self.res / "handsoff-source.zip").write_bytes(bundled)
        (self.res / "handsoff-source.sha256").write_text(f"{sha(bundled)}  handsoff-source.zip\n")
        (self.res / "release.pub").write_text("TESTKEY\n")
        self.bundled = sha(bundled)

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                p.wait()

    def fake(self, name, body):
        path = self.bin / name
        path.write_text(body)
        path.chmod(0o755)
        return str(path)

    def write_fakes(self):
        py = sys.executable
        calls = self.calls
        self.env = {
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": str(self.tmp),
            "HANDSOFF_SUPPORT_DIR": str(self.support),
            "HANDSOFF_APP_RESOURCES": str(self.res),
            "HANDSOFF_TEST_PORT": str(self.port),
            "HANDSOFF_TEST_HEALTH_SECONDS": "4",
            "HANDSOFF_TEST_CURL": self.fake("curl", f"""#!{py}
import os, sys
args = sys.argv[1:]
url = next(a for a in args if a.startswith("http"))
if url.startswith("http://127.0.0.1"):
    os.execv("/usr/bin/curl", ["curl", *args])
name = url.split("?")[0].rsplit("/", 1)[-1]
open({str(calls)!r}, "a").write("download " + name + "\\n")
src = os.path.join({str(self.rel)!r}, name)
if not os.path.exists(src):
    sys.exit(22)
out = args[args.index("-o") + 1]
open(out, "wb").write(open(src, "rb").read())
"""),
            "HANDSOFF_TEST_SHASUM": self.fake("shasum", f"""#!{py}
import hashlib, sys
print(hashlib.sha256(open(sys.argv[-1], "rb").read()).hexdigest() + "  " + sys.argv[-1])
"""),
            "HANDSOFF_TEST_UNZIP": self.fake("unzip", f"""#!{py}
import sys, zipfile
a = sys.argv[1:]
zipfile.ZipFile(a[a.index("-d") - 1]).extractall(a[a.index("-d") + 1])
"""),
            "HANDSOFF_TEST_DITTO": self.fake("ditto", '#!/bin/bash\nset -e\nmkdir -p "$2"\ncp -R "$1"/. "$2"\n'),
            "HANDSOFF_TEST_OPEN": self.fake("open", f'#!/bin/bash\necho "open $*" >> {calls}\n'),
            "HANDSOFF_TEST_UNAME": self.fake("uname", "#!/bin/bash\necho arm64\n"),
            "HANDSOFF_TEST_CAFFEINATE": self.fake("caffeinate", "#!/bin/bash\nexit 0\n"),
            "HANDSOFF_TEST_VERIFY": self.fake("verify-source", f"""#!{py}
import hashlib, sys
key, path, sig = sys.argv[1:4]
try:
    ok = key == "TESTKEY" and open(sig).read().strip() == "GOOD:" + hashlib.sha256(open(path, "rb").read()).hexdigest()
except OSError:
    ok = False
sys.exit(0 if ok else 1)
"""),
            "HANDSOFF_TEST_UV": self.fake("uv", f"""#!{py}
import os, sys
a = sys.argv[1:]
log = open({str(calls)!r}, "a")
if a[:1] == ["python"]:
    sys.exit(0)
if a[:1] == ["venv"]:
    env = a[-1]
    os.makedirs(env + "/bin", exist_ok=True)
    wrapper = env + "/bin/python"
    open(wrapper, "w").write('''#!/bin/bash
if [[ "$*" == "-m playwright install --dry-run chromium" ]]; then
  if [[ -n "$HANDSOFF_TEST_NO_DRYRUN" ]]; then exit 1; fi
  echo "browser: chromium version 1"
  echo "  Install location:    $PLAYWRIGHT_BROWSERS_PATH/${{HANDSOFF_TEST_PW_DIR:-chromium-test}}"
  exit 0
fi
if [[ "$1 $2 $3" == "-m playwright install" ]]; then
  echo "playwright install" >> {calls}
  mkdir -p "$PLAYWRIGHT_BROWSERS_PATH/${{HANDSOFF_TEST_PW_DIR:-chromium-test}}"
  exit 0
fi
exec {py} "$@"
''')
    os.chmod(wrapper, 0o755)
    log.write("venv " + os.path.basename(env) + "\\n")
    sys.exit(0)
if a[:2] == ["pip", "install"]:
    req = a[a.index("-r") + 1]
    log.write("pip " + req + "\\n")
    sys.exit(1 if "FAIL_INSTALL" in open(req).read() else 0)
sys.exit(2)
"""),
        }

    # -- release helpers --
    def publish(self, data, sig="good", sha_text=None):
        (self.rel / "handsoff-source.zip").write_bytes(data)
        (self.rel / "handsoff-source.sha256").write_text((sha_text or sha(data)) + "  handsoff-source.zip\n")
        sig_file = self.rel / "handsoff-source.zip.sig"
        if sig == "missing":
            sig_file.unlink(missing_ok=True)
        else:
            sig_file.write_text("GOOD:" + (sha(data) if sig == "good" else "0" * 64))
        return sha(data)

    def read(self, name):
        try:
            return (self.support / name).read_text().strip()
        except FileNotFoundError:
            return None

    def status(self):
        return json.loads(self.read("last-update.json"))

    def calls_text(self):
        return self.calls.read_text()

    def ping(self):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/ping", timeout=1) as r:
                return json.loads(r.read())
        except Exception:
            return None

    def start(self, extra=None):
        (self.support / "last-update.json").unlink(missing_ok=True)
        self.calls.write_text("")
        env = dict(self.env, **(extra or {}))
        p = subprocess.Popen(["/bin/bash", str(BOOTSTRAP)], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, start_new_session=True)
        self.procs.append(p)
        return p

    def launch_ok(self, extra=None):
        """Run bootstrap until the app answers and last-update.json is written, then SIGTERM it."""
        p = self.start(extra)
        deadline = time.time() + 30
        while time.time() < deadline:
            if p.poll() is not None:
                self.fail("bootstrap exited early:\n" + p.stdout.read().decode())
            if self.read("last-update.json"):
                break
            time.sleep(0.1)
        else:
            os.killpg(p.pid, signal.SIGTERM)
            out = p.communicate(timeout=20)[0].decode(errors="replace")
            self.fail("bootstrap never got ready in 30 s. Its output:\n" + out[-4000:])
        state = self.status()
        ping = self.ping()
        p.send_signal(signal.SIGTERM)
        out, _ = p.communicate(timeout=20)
        self.assertEqual(p.returncode, 0, out.decode())
        if ping and ping.get("pid"):
            with self.assertRaises(ProcessLookupError, msg="web.py must stop with bootstrap"):
                os.kill(ping["pid"], 0)
        return state, ping, out.decode()

    def launch_fail(self, extra=None):
        p = self.start(extra)
        out, _ = p.communicate(timeout=60)
        return p.returncode, out.decode()


class Bootstrap(BootstrapBase):
    def test_a_fresh_install_then_good_update(self):
        v1 = self.publish(make_zip(build=1))
        state, ping, out = self.launch_ok()
        self.assertEqual((state["state"], state["version"], state["previous"]), ("updated", v1, None))
        self.assertEqual(ping["version"], v1, "HANDSOFF_VERSION is exported")
        self.assertEqual(ping["log"], str(self.support / "logs"))
        self.assertEqual(self.read("current"), v1)
        self.assertIn(f"open http://127.0.0.1:{self.port}/", self.calls_text())
        log = (self.support / "logs" / "launcher.log").read_text()
        self.assertRegex(log, r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d Checking for the latest HandsOff beta")
        self.assertIn("fake web.py up", log, "web.py output is in the launcher log")

        v2 = self.publish(make_zip(build=2))
        state, ping, _ = self.launch_ok()
        self.assertEqual((state["state"], state["version"], state["previous"]), ("updated", v2, v1))
        self.assertEqual((self.read("current"), self.read("previous")), (v2, v1))

        state, _, _ = self.launch_ok()
        self.assertEqual(state["state"], "same")
        self.assertNotIn("download handsoff-source.zip\n", self.calls_text())

    def starts(self):
        try:
            return (self.support / "starts.log").read_text().count("start")
        except FileNotFoundError:
            return 0

    def test_r3_restart_request_with_exit_75_runs_bootstrap_again(self):
        self.publish(make_zip("restart", build=1))
        p = self.start()
        deadline = time.time() + 40
        while time.time() < deadline and not (self.starts() >= 2 and self.ping()):
            self.assertIsNone(p.poll(), "bootstrap must keep running across the restart")
            time.sleep(0.2)
        self.assertEqual(self.starts(), 2)
        self.assertFalse((self.support / "restart-request").exists())
        self.assertIsNotNone(self.ping())
        p.send_signal(signal.SIGTERM)
        out, _ = p.communicate(timeout=20)
        self.assertEqual(p.returncode, 0, out.decode())
        self.assertIn("Restarting HandsOff to update.", out.decode())
        log = (self.support / "logs" / "launcher.log").read_text()
        self.assertEqual(log.count("Restarting HandsOff to update."), 1, "no doubled log lines")

    def test_r3_exit_75_without_the_file_is_an_ordinary_exit(self):
        self.publish(make_zip("restart_nofile", build=1))
        code, out = self.launch_fail()
        self.assertEqual(code, 75, out)
        self.assertEqual(self.starts(), 1)
        self.assertNotIn("Restarting HandsOff", out)

    def test_b_unverified_update_keeps_installed(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        for case, kwargs, words in (
            ("bad signature", {"sig": "bad"}, "signature didn't verify"),
            ("missing signature", {"sig": "missing"}, "no signature"),
            ("sha mismatch", {"sha_text": "a" * 64}, "didn't match its SHA-256"),
        ):
            with self.subTest(case):
                bad = self.publish(make_zip(build=50 + len(case)), **kwargs)
                state, ping, _ = self.launch_ok()
                self.assertEqual((state["state"], state["version"]), ("kept_installed", v1))
                self.assertIn(words, state["message"])
                self.assertEqual(ping["version"], v1)
                self.assertFalse((self.support / "versions" / bad).exists())
                self.assertEqual(self.read("current"), v1)

    def test_b_no_installed_version_uses_bundled(self):
        self.publish(make_zip(build=1), sig="bad")
        state, ping, _ = self.launch_ok()
        self.assertEqual((state["state"], state["version"]), ("bundled", self.bundled))
        self.assertEqual(self.read("current"), self.bundled)

    def test_b_offline_and_no_verifier(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        self.publish(make_zip(build=2))
        state, _, _ = self.launch_ok({"HANDSOFF_TEST_VERIFY": str(self.tmp / "missing-verifier")})
        self.assertEqual((state["state"], state["version"]), ("kept_installed", v1))
        self.assertIn("can't check signatures", state["message"])
        for f in self.rel.iterdir():
            f.unlink()
        state, _, _ = self.launch_ok()
        self.assertEqual((state["state"], state["version"]), ("kept_installed", v1))

    def test_c_crashing_update_rolls_back_and_is_not_retried(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        v2 = self.publish(make_zip("crash", build=2))
        state, ping, out = self.launch_ok()
        self.assertEqual((state["state"], state["version"]), ("rolled_back", v1))
        self.assertEqual(ping["version"], v1)
        self.assertIn("Rolling back", out)
        self.assertEqual(self.read("current"), v1)
        self.assertIsNone(self.read("previous"))
        self.assertEqual(self.read("skip-version"), v2)
        state, _, _ = self.launch_ok()  # same bad release still up: not tried again
        self.assertEqual((state["state"], state["version"]), ("kept_installed", v1))
        v3 = self.publish(make_zip(build=3))  # a newer release is tried
        state, _, _ = self.launch_ok()
        self.assertEqual((state["state"], state["version"]), ("updated", v3))

    def test_c_hanging_update_rolls_back(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        self.publish(make_zip("hang", build=2))
        state, _, out = self.launch_ok({"HANDSOFF_TEST_HEALTH_SECONDS": "2"})
        self.assertEqual((state["state"], state["version"]), ("rolled_back", v1))
        self.assertIn("didn't answer within 2 seconds", out)

    def test_c_nothing_starts(self):
        self.publish(make_zip("crash", build=1))
        code, out = self.launch_fail()
        self.assertEqual(code, 1)
        self.assertEqual(self.status()["state"], "failed")
        self.assertIsNone(self.read("current"), "current is never written before a version answers")

    def test_c_failed_install_keeps_installed(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        v2 = self.publish(make_zip(build=2, requirements="FAIL_INSTALL==1\n"))
        state, _, _ = self.launch_ok()
        self.assertEqual((state["state"], state["version"]), ("rolled_back", v1))
        self.assertEqual(self.read("skip-version"), v2)

    def test_d_env_keyed_by_requirements(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        self.assertEqual(self.calls_text().count("pip "), 1)
        self.assertEqual(self.calls_text().count("playwright install"), 1)
        v2 = self.publish(make_zip(build=2))
        self.launch_ok()
        self.assertEqual(self.calls_text().count("pip "), 0, "same requirements: env reused")
        self.assertEqual(self.calls_text().count("playwright install"), 0)
        envs = sorted(p.name for p in (self.support / "envs").iterdir())
        self.assertEqual(len(envs), 1)
        self.assertEqual(self.read(f"versions/{v1}/.env-name"), envs[0])
        self.assertEqual(self.read(f"versions/{v2}/.env-name"), envs[0])

        v3 = self.publish(make_zip(build=3, requirements="pyyaml==6.0.3\nplaywright==9.9\n"))
        self.launch_ok()
        self.assertEqual(self.calls_text().count("pip "), 1)
        self.assertEqual(self.calls_text().count("playwright install"), 1)
        self.assertEqual(sorted(p.name for p in (self.support / "versions").iterdir()), sorted([v2, v3]))
        self.assertEqual(len(list((self.support / "envs").iterdir())), 2, "envs of current and previous kept")

        self.publish(make_zip(build=4, requirements="pyyaml==6.0.3\nplaywright==9.9\n"))
        self.launch_ok()  # v3 and v4 share an env; v2's env goes
        self.assertEqual(len(list((self.support / "envs").iterdir())), 1)

    def test_e_use_previous_swaps_once(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        v2 = self.publish(make_zip(build=2))
        self.launch_ok()
        (self.support / "use-previous").touch()
        state, ping, _ = self.launch_ok()
        self.assertEqual((state["state"], state["version"], state["previous"]), ("rolled_back", v1, v2))
        self.assertEqual((self.read("current"), self.read("previous")), (v1, v2))
        self.assertFalse((self.support / "use-previous").exists())
        self.assertNotIn("download", self.calls_text(), "no download when going back")
        state, _, _ = self.launch_ok()  # v2 is still the release: not reinstalled
        self.assertEqual((state["state"], state["version"]), ("kept_installed", v1))

    def test_e_use_previous_without_previous(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        (self.support / "use-previous").touch()
        state, _, out = self.launch_ok()
        self.assertEqual((state["state"], state["version"]), ("same", v1))
        self.assertIn("no previous version", out)

    def test_f_port_used_by_another_app(self):
        # Not `python -m http.server`: its bind asks DNS for this machine's name, which stalls 30 s+ on
        # GitHub's Macs, so the port wasn't open yet when the launcher looked.
        code = ("import socketserver, http.server as h\n"
                "class S(h.HTTPServer):\n"
                "    def server_bind(self):\n"
                "        socketserver.TCPServer.server_bind(self)\n"
                "        self.server_name, self.server_port = self.server_address[:2]\n"
                f"S(('127.0.0.1', {self.port}), h.SimpleHTTPRequestHandler).serve_forever()\n")
        other = subprocess.Popen([sys.executable, "-c", code],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.procs.append(other)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            self.fail("the stand-in app never opened its port")
        code, out = self.launch_fail()
        self.assertEqual(code, 1)
        self.assertIn(f"Port {self.port} is used by another app. Quit it and open HandsOff again.", out)
        self.assertNotIn("open ", self.calls_text())

    def test_f_second_launch_opens_running_app(self):
        self.publish(make_zip(build=1))
        first = self.start()
        for _ in range(300):
            if self.ping():
                break
            time.sleep(0.1)
        code, out = self.launch_fail()
        self.assertEqual(code, 0, out)
        self.assertIn("already running", out)
        self.assertIn("open http://", self.calls_text())
        first.send_signal(signal.SIGTERM)
        first.communicate(timeout=20)

    def test_legacy_web_without_ping_is_accepted_by_header(self):
        v1 = self.publish(make_zip("legacy", build=1))
        state, ping, _ = self.launch_ok()
        self.assertIsNone(ping)
        self.assertEqual((state["state"], state["version"]), ("updated", v1))

    def test_gmail_client_secret_from_app_bundle(self):
        self.publish(make_zip(build=1))
        _, ping, _ = self.launch_ok()
        self.assertIsNone(ping["gmail"])
        (self.res / "gmail-oauth-client-secret").write_text("desktop-client-credential")
        _, ping, _ = self.launch_ok()
        self.assertEqual(ping["gmail"], "desktop-client-credential")

    def test_log_rotates_at_5mb(self):
        logs = self.support / "logs"
        logs.mkdir(parents=True)
        (logs / "launcher.log").write_bytes(b"x" * (5 * 1024 * 1024 + 1))
        (logs / "launcher.log.1").write_text("older\n")
        self.publish(make_zip(build=1))
        self.launch_ok()
        self.assertEqual((logs / "launcher.log.2").read_text(), "older\n")
        self.assertEqual((logs / "launcher.log.1").stat().st_size, 5 * 1024 * 1024 + 1)
        self.assertLess((logs / "launcher.log").stat().st_size, 100_000)


# ---------- R4: launcher window steps (the @@ line protocol) ----------

STEP_IDS = ["download", "python", "packages", "browser", "start"]


def protocol(out):
    """The @@step / @@ready / @@failed lines of bootstrap's output, as tuples."""
    found = []
    for line in out.splitlines():
        if not line.startswith("@@"):
            continue
        words = line.split()
        found.append((words[0][2:], *words[1:]))
    return found


def sequences(lines):
    """Split into runs of steps: a new one starts at a download step once the last one's download ended."""
    runs = []
    for item in lines:
        if item[0] == "step" and item[1] == "download":
            ended = runs and any(i[1] == "download" and i[2] != "start" for i in runs[-1] if i[0] == "step")
            if not runs or ended:
                runs.append([])
        if runs:
            runs[-1].append(item)
    return runs


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "needs swiftc (macOS CI has it)")
class SwiftCompiles(unittest.TestCase):
    """R4: the launcher window is only built on pushes to main, so type-check the Swift on every PR."""
    def test_app_typechecks(self):
        app = ROOT / "mac" / "release" / "HandsOffApp.swift"
        r = subprocess.run(["swiftc", "-parse-as-library", "-typecheck", "-framework", "AppKit",
                            "-framework", "SwiftUI", str(app)], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-4000:])


class LauncherSteps(BootstrapBase):
    def check_ok(self, run, version, expect=None):
        """All 5 ids once, in order, each ending done/skip, then @@ready <sha12>."""
        steps = [i for i in run if i[0] == "step"]
        ends = {}
        for item in steps:
            ends[item[1]] = item[2]
        self.assertEqual([i[1] for i in steps if i[2] in ("done", "skip", "fail")], STEP_IDS, run)
        for id_ in STEP_IDS:
            self.assertIn(ends[id_], ("done", "skip"), run)
        self.assertEqual(run[-1], ("ready", version[:12]), run)
        for id_, state in (expect or {}).items():
            self.assertEqual(ends[id_], state, (id_, run))

    def runs(self, out):
        return sequences(protocol(out))

    def test_fresh_install_runs_every_step(self):
        v1 = self.publish(make_zip(build=1))
        _, _, out = self.launch_ok()
        runs = self.runs(out)
        self.assertEqual(len(runs), 1)
        self.check_ok(runs[0], v1, {"download": "done", "packages": "done", "browser": "done", "start": "done"})
        self.assertIn("Checking for the latest HandsOff beta", out, "say lines stay")

    def test_cached_version_skips_everything_but_start(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        _, _, out = self.launch_ok()
        runs = self.runs(out)
        self.assertEqual(len(runs), 1)
        self.check_ok(runs[0], v1, {"download": "skip", "python": "skip", "packages": "skip",
                                    "browser": "skip", "start": "done"})

    def test_new_version_same_requirements_downloads_only(self):
        self.publish(make_zip(build=1))
        self.launch_ok()
        v2 = self.publish(make_zip(build=2))
        _, _, out = self.launch_ok()
        self.check_ok(self.runs(out)[0], v2, {"download": "done", "packages": "skip", "browser": "skip"})

    def test_r18_updated_line_only_after_a_real_install(self):
        v1 = self.publish(make_zip(build=1))
        _, _, out = self.launch_ok()
        first = protocol(out)
        self.assertEqual(first[-2][0], "updated")
        self.assertEqual(first[-2][-1], v1[:12])
        self.assertEqual(first[-1], ("ready", v1[:12]))
        v2 = self.publish(make_zip(build=2))
        _, _, out = self.launch_ok()
        again = protocol(out)
        self.assertEqual(again[-2], ("updated", v1[:12], v2[:12]))
        self.assertEqual(again[-1], ("ready", v2[:12]))
        _, _, out = self.launch_ok()  # cached
        self.assertNotIn("updated", [i[0] for i in protocol(out)])

    def test_bundled_install_counts_as_download(self):
        self.publish(make_zip(build=1), sig="bad")
        _, _, out = self.launch_ok()
        self.check_ok(self.runs(out)[0], self.bundled, {"download": "done"})

    def test_offline_keeps_installed_version(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        for f in self.rel.iterdir():
            f.unlink()
        _, _, out = self.launch_ok()
        self.check_ok(self.runs(out)[0], v1, {"download": "skip"})
        self.assertIn("Keeping the installed version", out)

    def test_use_previous(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        self.publish(make_zip(build=2))
        self.launch_ok()
        (self.support / "use-previous").touch()
        _, _, out = self.launch_ok()
        runs = self.runs(out)
        self.assertEqual(len(runs), 1)
        self.check_ok(runs[0], v1, {"download": "skip"})

    def test_rollback_emits_a_second_sequence(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        self.publish(make_zip("crash", build=2))
        _, _, out = self.launch_ok()
        runs = self.runs(out)
        self.assertEqual(len(runs), 2, runs)
        first, second = runs
        self.assertIn(("step", "start", "fail"), first)
        self.assertNotIn("ready", [i[0] for i in first])
        self.check_ok(second, v1, {"download": "skip", "start": "done"})
        self.assertIn("Rolling back", out)

    def test_hanging_start_fails_the_start_step(self):
        self.publish(make_zip(build=1))
        self.launch_ok()
        self.publish(make_zip("hang", build=2))
        _, _, out = self.launch_ok({"HANDSOFF_TEST_HEALTH_SECONDS": "2"})
        self.assertIn(("step", "start", "fail"), self.runs(out)[0])

    def test_failed_install_fails_packages_then_rolls_back(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        self.publish(make_zip(build=2, requirements="FAIL_INSTALL==1\n"))
        _, _, out = self.launch_ok()
        runs = self.runs(out)
        self.assertEqual(len(runs), 2, runs)
        self.assertIn(("step", "packages", "fail"), runs[0])
        self.check_ok(runs[1], v1)

    def test_nothing_starts_ends_with_failed(self):
        self.publish(make_zip("crash", build=1))
        code, out = self.launch_fail()
        self.assertEqual(code, 1)
        lines = protocol(out)
        self.assertEqual(lines[-1][0], "failed", lines)
        self.assertIn(("step", "start", "fail"), lines)
        self.assertNotIn("ready", [i[0] for i in lines])

    def test_port_used_by_another_app_ends_with_failed(self):
        code = ("import socketserver, http.server as h\n"
                "class S(h.HTTPServer):\n"
                "    def server_bind(self):\n"
                "        socketserver.TCPServer.server_bind(self)\n"
                "        self.server_name, self.server_port = self.server_address[:2]\n"
                f"S(('127.0.0.1', {self.port}), h.SimpleHTTPRequestHandler).serve_forever()\n")
        other = subprocess.Popen([sys.executable, "-c", code],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.procs.append(other)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            self.fail("the stand-in app never opened its port")
        code, out = self.launch_fail()
        self.assertEqual(code, 1)
        lines = protocol(out)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0][0], "failed")

    def test_already_running_skips_every_step(self):
        v1 = self.publish(make_zip(build=1))
        first = self.start()
        for _ in range(300):
            if self.ping():
                break
            time.sleep(0.1)
        for _ in range(300):  # current is written just after the port answers
            if self.read("current") == v1:
                break
            time.sleep(0.1)
        code, out = self.launch_fail()
        self.assertEqual(code, 0, out)
        lines = protocol(out)
        self.assertEqual(lines[:5], [("step", i, "skip") for i in STEP_IDS])
        self.assertEqual(lines[5], ("ready", v1[:12]))
        first.send_signal(signal.SIGTERM)
        first.communicate(timeout=20)

    def test_r3_restart_emits_a_fresh_sequence(self):
        v1 = self.publish(make_zip("restart", build=1))
        p = self.start()
        deadline = time.time() + 40
        log = self.support / "logs" / "launcher.log"
        ready = False
        try:
            while time.time() < deadline and p.poll() is None:
                text = log.read_text() if log.exists() else ""
                runs = self.runs(text)
                if len(runs) >= 2 and runs[1] and runs[1][-1] == ("ready", v1[:12]):
                    ready = True
                    break
                time.sleep(0.2)
        finally:
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
            out, _ = p.communicate(timeout=20)
        final_log = log.read_text() if log.exists() else out.decode()
        self.assertTrue(ready, "second bootstrap run did not emit @@ready before the existing 40 s deadline:\n" + final_log[-4000:])
        runs = self.runs(out.decode())
        self.assertEqual(len(runs), 2, runs)
        self.check_ok(runs[0], v1, {"download": "done"})
        self.check_ok(runs[1], v1, {"download": "skip", "python": "skip", "packages": "skip", "browser": "skip"})

    def starts(self):
        try:
            return (self.support / "starts.log").read_text().count("start")
        except FileNotFoundError:
            return 0

    def test_machine_lines_are_not_timestamped(self):
        self.publish(make_zip(build=1))
        _, _, out = self.launch_ok()
        for line in out.splitlines():
            if "@@" in line:
                self.assertTrue(line.startswith("@@"), line)
        self.assertGreater(len(protocol(out)), 5)

    def test_swift_reads_the_protocol_and_hides_it(self):
        swift = (RELEASE / "HandsOffApp.swift").read_text()
        for needle in ('hasPrefix("@@")', '"@@step"', '"@@ready"', '"@@failed"', "DisclosureGroup(\"Details\"",
                       "Open dashboard", "already set up", "Version \\(version)"):
            self.assertIn(needle, swift)
        for id_ in STEP_IDS:
            self.assertIn(f'SetupStep(id: "{id_}"', swift)
        # protocol lines go to the state machine, not to the visible log
        self.assertLess(swift.index("handleMachineLine(part)"), swift.index("lines.append(Bootstrap.dropTime(part))"))
        self.assertIn("detailsOpen = true", swift)
        self.assertIn("Use previous version", swift)
        self.assertIn("stopForQuit", swift)

    def test_bootstrap_documents_the_protocol(self):
        text = BOOTSTRAP.read_text()
        self.assertIn("@@step <id> <state> [eta]", text)
        self.assertIn("Port $PORT is used", text)


PW2 = "pyyaml==6.0.3\nplaywright==9.9\n"


class DiskUse(BootstrapBase):
    """R13: browser pruning and "update next time"."""

    def browsers(self):
        return self.support / "browsers" / "arm64"

    def test_a_unused_browser_builds_are_pruned(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok({"HANDSOFF_TEST_PW_DIR": "chromium-a"})
        self.publish(make_zip(build=2, requirements=PW2))
        self.launch_ok({"HANDSOFF_TEST_PW_DIR": "chromium-b"})
        b = self.browsers()
        for name in ("chromium-old", "chromium_headless_shell-old", "ffmpeg-old", ".links", "notes-keep"):
            (b / name).mkdir()
            (b / name / "f").write_text("x")
        self.publish(make_zip(build=3, requirements=PW2))
        self.launch_ok({"HANDSOFF_TEST_PW_DIR": "chromium-b"})  # v2 and v3 kept: env A is gone
        self.assertEqual(sorted(p.name for p in b.iterdir()), [".links", "chromium-b", "notes-keep"])
        self.assertEqual(self.read(f"versions/{v1}/.env-name"), None)

    def test_a2_both_kept_envs_keep_their_builds(self):
        self.publish(make_zip(build=1))
        self.launch_ok({"HANDSOFF_TEST_PW_DIR": "chromium-a"})
        self.publish(make_zip(build=2, requirements=PW2))
        self.launch_ok({"HANDSOFF_TEST_PW_DIR": "chromium-b"})
        (self.browsers() / "chromium-old").mkdir()
        self.publish(make_zip(build=3, requirements=PW2))
        self.launch_ok({"HANDSOFF_TEST_PW_DIR": "chromium-b"})
        names = sorted(p.name for p in self.browsers().iterdir())
        self.assertEqual(names, ["chromium-b"])
        envs = sorted(p.name for p in (self.support / "envs").iterdir())
        self.assertEqual(len(envs), 1)
        self.assertEqual((self.support / "envs" / envs[0] / ".playwright-dirs").read_text().strip(), "chromium-b")

    def test_b_a_kept_env_without_a_record_prunes_nothing(self):
        self.publish(make_zip(build=1))
        self.launch_ok({"HANDSOFF_TEST_NO_DRYRUN": "1"})
        env = next((self.support / "envs").iterdir())
        self.assertFalse((env / ".playwright-dirs").exists())
        (self.browsers() / "chromium-old").mkdir()
        self.publish(make_zip(build=2))
        self.launch_ok({"HANDSOFF_TEST_NO_DRYRUN": "1"})
        self.assertTrue((self.browsers() / "chromium-old").is_dir())
        self.assertTrue((self.browsers() / "chromium-test").is_dir())

    def test_c_data_is_never_touched(self):
        self.publish(make_zip(build=1))
        self.launch_ok()
        mine = self.support / "data" / "profiles" / "someone"
        mine.mkdir(parents=True)
        (mine / "tracker.csv").write_text("keep\n")
        (self.support / "data" / "logo-cache").mkdir()
        (self.browsers() / "chromium-old").mkdir()
        self.publish(make_zip(build=2))
        self.launch_ok()
        self.assertFalse((self.browsers() / "chromium-old").exists())
        self.assertEqual((mine / "tracker.csv").read_text(), "keep\n")
        self.assertTrue((self.support / "data" / "logo-cache").is_dir())

    def test_d_offer_only_for_a_download_that_needs_one(self):
        self.publish(make_zip(build=1))
        _, _, out = self.launch_ok()
        self.assertNotIn("@@offer", out, "first install: nothing to fall back to")
        self.publish(make_zip(build=2))  # same requirements: no env, no browser
        _, _, out = self.launch_ok()
        self.assertNotIn("@@offer", out)
        v3 = self.publish(make_zip(build=3, requirements=PW2))
        _, _, out = self.launch_ok()
        self.assertIn(f"@@offer defer {v3}\n", out)
        self.assertEqual(out.count("@@offer"), 1)
        self.assertLess(out.index("@@offer"), out.index("@@step python start"))
        _, _, out = self.launch_ok()  # now current: cached path
        self.assertNotIn("@@offer", out)

    def test_e_defer_starts_current_once_and_installs_next_time(self):
        v1 = self.publish(make_zip(build=1))
        self.launch_ok()
        v2 = self.publish(make_zip(build=2, requirements=PW2))
        (self.support / "defer-update").write_text(v2 + "\n")
        state, ping, out = self.launch_ok()
        self.assertEqual(ping["version"], v1)
        self.assertEqual(self.read("current"), v1)
        self.assertEqual(state["state"], "kept_installed")
        self.assertIn("The update installs next time you open HandsOff.", state["message"])
        self.assertIn("Started the current version. The update installs next time", out)
        self.assertFalse((self.support / "defer-update").exists())
        calls = self.calls_text()
        self.assertNotIn("download handsoff-source.zip", calls)
        self.assertNotIn("pip ", calls)
        self.assertNotIn("venv ", calls)
        self.assertNotIn("@@offer", out)
        state, ping, out = self.launch_ok()
        self.assertEqual(ping["version"], v2)
        self.assertEqual(self.read("current"), v2)
        self.assertEqual(self.calls_text().count("pip "), 1)

    def test_g_swift_offers_the_button(self):
        swift = (RELEASE / "HandsOffApp.swift").read_text()
        for needle in ('case "@@offer"', "defer-update", "Start the current version now, update next time"):
            self.assertIn(needle, swift)

    def test_f_defer_for_another_version_is_ignored(self):
        self.publish(make_zip(build=1))
        self.launch_ok()
        v2 = self.publish(make_zip(build=2, requirements=PW2))
        (self.support / "defer-update").write_text("0" * 64 + "\n")
        _, ping, _ = self.launch_ok()
        self.assertEqual(ping["version"], v2)
        self.assertFalse((self.support / "defer-update").exists())


if __name__ == "__main__":
    unittest.main()
