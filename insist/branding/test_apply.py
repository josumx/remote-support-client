#!/usr/bin/env python3
"""Pruebas de apply.py (biblioteca estándar; no necesitan rsvg-convert ni node).

    python3 -B -m unittest discover -s insist/branding -p 'test_*.py' -v

Trabajan en directorios temporales: cada prueba monta una raíz con copias de los catorce
archivos de texto gestionados, los iconos y las marcas del repositorio, más una marca
sintética «zz» en la que todos los campos son distintos, de modo que una regla mal
cableada salta a la vista. Del árbol real solo se lee, y solo se le pide que sea la
marca «insist». Ninguna prueba lleva escrito el nombre ni el host de una marca real.
"""
import base64, contextlib, copy, hashlib, importlib.util, io, json, os, re, shutil, subprocess, sys, tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True      # sin __pycache__ junto a los scripts

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name, str(HERE / (name + ".py")))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


apply = _load("apply")
build_icons = _load("build_icons")

ZZ = {
    "schema": 1,
    "id": "zz",
    "company": "ZZ Compañía (Test)",
    "app_name": "ZzApp",
    "display_name": "Zz Display",
    "description": "Zz Descripción",
    "panel_title": "Zz Panel",
    "server": {
        "host": "zz-id.example.test",
        "relay": "zz-relay.example.test",
        "key": base64.b64encode(bytes(range(1, 33))).decode("ascii"),
        "api": "https://zz-api.example.test:8443/sub",
    },
    "update": {
        "base_url": "https://zz-upd.example.test/updates",
        "package_id": "zz.pkg",
    },
    "home_url": "https://zz-home.example.test/x/",
    "android": {
        "application_id": "zz.example.app",
    },
    "windows": {
        "company_name": "ZZ Windows Co",
        "staging_dir": "ZzStage",
    },
    "quicksupport": {
        "app_name": "ZzQuick",
        "profile": "insist/editions/zz-quick.json",
    },
    "icons": {
        "ink": "#010203",
        "tile": "#040506",
        "paper": "#070809",
        "accent": "#0A0B0C",
        "home_logo": False,
    },
    "provisional": [],
}
ZZ_KEY = ZZ["server"]["key"]

# Segunda marca sintética, también distinta en todo, para las pruebas de unicidad.
YY = copy.deepcopy(ZZ)
YY.update({"id": "yy", "company": "YY Co", "app_name": "YyApp", "display_name": "Yy Display",
           "description": "Yy Desc", "panel_title": "Yy Panel", "home_url": "https://yy-home.example.test/"})
YY["server"] = {"host": "yy-id.example.test", "relay": "yy-relay.example.test",
                "key": base64.b64encode(bytes(range(101, 133))).decode("ascii"),
                "api": "https://yy-api.example.test"}
YY["update"] = {"base_url": "https://yy-upd.example.test/updates", "package_id": "yy.pkg"}
YY["android"] = {"application_id": "yy.example.app"}
YY["windows"] = {"company_name": "YY Windows Co", "staging_dir": "YyStage"}
YY["quicksupport"] = {"app_name": "YyQuick", "profile": "insist/editions/yy-quick.json"}


def canonical(document):
    return (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def changed(document, path, value):
    """Copia del documento con la clave «a.b» cambiada."""
    result = copy.deepcopy(document)
    node = result
    keys = path.split(".")
    for key in keys[:-1]:
        node = node[key]
    node[keys[-1]] = value
    return result


def write_brand(root, document, raw=None, folder=None):
    path = Path(root) / apply.BRANDS_DIR / (folder or document["id"]) / "brand.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(document) if raw is None else raw)
    return path


# Logotipos de la pantalla principal que trae la marca versionada (insist): 0 o 2.
HOME_LOGOS_IN_TREE = sum((REPO / relative).is_file() for relative in apply.OPTIONAL_ICON_TARGETS)


def make_root(root):
    """Raíz temporal: archivos gestionados e iconos del árbol real, sus marcas y «zz»."""
    root = Path(root)
    for relative in apply.TEXT_FILES + apply.ICON_TARGETS:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(REPO / relative), str(target))
    for relative in apply.OPTIONAL_ICON_TARGETS:   # solo si la marca versionada (insist) los trae
        if (REPO / relative).is_file():
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(REPO / relative), str(target))
    shutil.copytree(str(REPO / apply.BRANDS_DIR), str(root / apply.BRANDS_DIR))
    write_brand(root, ZZ)
    source = root / apply.BRANDS_DIR / "insist" / "icons"
    for relative in apply.ICON_TARGETS + apply.SCITER_ICONS:
        target = root / apply.BRANDS_DIR / "zz" / "icons" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((source / relative).read_bytes() + b"zz")   # copia reconocible
    return root


def snapshot(root):
    """{ruta: (bytes, permisos)} de todo lo que hay bajo la raíz."""
    root = Path(root)
    return {item.relative_to(root).as_posix(): (item.read_bytes(), item.stat().st_mode)
            for item in sorted(root.rglob("*")) if item.is_file()}


def text_of(root, relative):
    return (Path(root) / relative).read_bytes().decode("utf-8")


def stripped_lines(root, relative):
    return [line.strip() for line in text_of(root, relative).replace("\r\n", "\n").split("\n")]


def to_crlf(root):
    for relative in apply.TEXT_FILES:
        path = Path(root) / relative
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))


class Case(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test_apply-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.root = make_root(self.tmp / "root")

    def run_cli(self, *argv, **environ):
        """Ejecuta apply.main en el proceso. -> (código, stdout, stderr)"""
        out, err = io.StringIO(), io.StringIO()
        arguments = [str(item) for item in argv]
        if "--root" not in arguments:
            arguments += ["--root", str(self.root)]
        with mock.patch.dict(os.environ, environ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = apply.main(arguments)
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def apply_ok(self, brand_id):
        code, out, err = self.run_cli(brand_id)
        self.assertEqual(code, 0, err)
        return out


class RealCheckout(unittest.TestCase):
    def test_committed_tree_is_the_insist_brand(self):
        apply.validate_all(REPO)
        self.assertEqual(apply.current_brand(REPO), "insist")
        self.assertEqual(apply.diff("insist", REPO), [])
        self.assertEqual(apply.scan_leftovers("insist", REPO), [])

    def test_generated_json_equals_committed_bytes(self):
        committed = (REPO / apply.CLIENT_JSON).read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(apply.plan("insist", REPO)[apply.CLIENT_JSON].encode("utf-8"), committed)

    def test_icon_targets_equal_build_icons(self):
        self.assertEqual(list(apply.ICON_TARGETS), build_icons.target_paths(False))
        self.assertEqual(len(apply.ICON_TARGETS), 54)
        self.assertEqual(len(set(apply.ICON_TARGETS)), 54)
        with_logos = build_icons.target_paths(True)
        self.assertEqual(len(with_logos), 56)
        self.assertEqual([path for path in with_logos if path not in apply.OPTIONAL_ICON_TARGETS],
                         list(apply.ICON_TARGETS))
        self.assertEqual([path for path in with_logos if path in apply.OPTIONAL_ICON_TARGETS],
                         list(apply.OPTIONAL_ICON_TARGETS))

    def test_icon_sets_match_their_masters_and_palette(self):
        self.assertEqual(apply.ICON_MASTERS, build_icons.MASTER_NAMES)
        self.assertEqual(apply.ICONS_STAMP, build_icons.STAMP)
        for brand_id in apply.brand_ids(REPO):
            with self.subTest(brand=brand_id):
                folder = REPO / apply.BRANDS_DIR / brand_id
                icons = json.loads((folder / "brand.json").read_bytes().decode("utf-8"))["icons"]
                self.assertEqual(apply.icons_source_digest(brand_id, REPO),
                                 build_icons.source_digest(folder / "masters", icons))
                self.assertIsNone(apply.stale_icons(brand_id, REPO))

    def test_scripts_carry_no_real_brand_value(self):
        brand = apply.load_brand("insist", REPO)
        for script in ("apply.py", "build_icons.py", "test_apply.py"):
            source = (HERE / script).read_text(encoding="utf-8")
            for value in (brand["app_name"], brand["display_name"], brand["company"], brand["server"]["host"],
                          brand["quicksupport"]["app_name"], brand["android"]["application_id"]):
                self.assertNotIn(value, source, script)


class Rules(Case):
    def test_each_rule_writes_its_own_value(self):
        before = {relative: text_of(self.root, relative).split("\n") for relative in apply.PATCHED_FILES}
        self.apply_ok("zz")
        expected = {
            apply.RUNNER_RC: [
                'VALUE "CompanyName", "ZZ Windows Co" "\\0"',                    # W1
                'VALUE "FileDescription", "Zz Descripción" "\\0"',               # W2
                'VALUE "OriginalFilename", "ZzApp.exe" "\\0"',                   # W3
                'VALUE "ProductName", "ZzApp" "\\0"',                            # W4
            ],
            apply.PORTABLE_TOML: [
                'ProductName = "ZzApp"',                                         # W5
                'OriginalFilename = "ZzApp.exe"',                                # W6
                'FileDescription = "Zz Descripción"',                            # W7
            ],
            apply.BUILD_GRADLE: ['applicationId "zz.example.app"'],              # A1
            apply.ANDROID_MANIFEST: [
                'android:label="Zz Display"',                                    # A2
                'android:label="Zz Display Input"',                              # A3
                '<data android:scheme="zzapp" />',                               # A4
            ],
            apply.STRINGS_XML: [
                '<string name="app_name">Zz Display</string>',                   # A5
            ],
            apply.MAIN_SERVICE: [
                'const val DEFAULT_NOTIFY_TITLE = "Zz Display"',                 # A8
                'val channelName = "Zz Display Service"',                        # A9
                'description = "Zz Display Service Channel"',                    # A10
            ],
            apply.BOOT_RECEIVER: [
                'Toast.makeText(context, "Zz Display is Open", Toast.LENGTH_LONG).show()',   # A11
            ],
            apply.INFO_PLIST: ['<string>Zz Display</string>'],                   # I1
            apply.MAC_APPINFO: ['PRODUCT_NAME = ZzApp'],                         # M1
        }
        for relative, lines in expected.items():
            found = stripped_lines(self.root, relative)
            for line in lines:
                self.assertEqual(found.count(line), 1, "%s: %s" % (relative, line))
        strings = text_of(self.root, apply.STRINGS_XML)
        self.assertIn("using virtual touch, when Zz Display screen sharing is established</string>", strings)   # A6
        self.assertIn(">Keeps the Zz Display remote desktop host available for", strings)                         # A7
        manifest = text_of(self.root, apply.ANDROID_MANIFEST)
        self.assertRegex(manifest, r'android:label="Zz Display"\n[ \t]*android:roundIcon=')
        self.assertRegex(manifest, r'android:label="Zz Display Input"\n[ \t]*android:permission=')
        plist = text_of(self.root, apply.INFO_PLIST)
        self.assertRegex(plist, r"<key>CFBundleDisplayName</key>\n[ \t]*<string>Zz Display</string>")
        self.assertEqual(stripped_lines(self.root, apply.MAC_PBXPROJ).count(
            "PRODUCT_BUNDLE_IDENTIFIER = zz.example.app;"), 3)                    # M2

        # Ninguna regla toca otra línea: cambian exactamente estas por archivo.
        touched = {apply.RUNNER_RC: 4, apply.PORTABLE_TOML: 3, apply.BUILD_GRADLE: 1, apply.ANDROID_MANIFEST: 3,
                   apply.STRINGS_XML: 3, apply.MAIN_SERVICE: 3, apply.BOOT_RECEIVER: 1, apply.INFO_PLIST: 1,
                   apply.MAC_APPINFO: 1, apply.MAC_PBXPROJ: 3, apply.UI_RS: 2}
        for relative, count in touched.items():
            after = text_of(self.root, relative).split("\n")
            self.assertEqual(len(after), len(before[relative]), relative)
            self.assertEqual(sum(1 for old, new in zip(before[relative], after) if old != new), count, relative)

    def test_sciter_icons_are_embedded_in_order(self):
        self.apply_ok("zz")
        icons = self.root / apply.BRANDS_DIR / "zz" / "icons"
        mac = base64.b64encode((icons / "_sciter/mac-128.png").read_bytes()).decode("ascii")
        app = base64.b64encode((icons / "_sciter/app-128.png").read_bytes()).decode("ascii")
        self.assertNotEqual(mac, app)
        found = re.findall(r'"data:image/png;base64,([A-Za-z0-9+/=]+)"', text_of(self.root, apply.UI_RS))
        self.assertEqual(found, [mac, app])

    def test_generated_rust(self):
        self.apply_ok("zz")
        self.assertEqual(text_of(self.root, apply.BRAND_RS), "\n".join([
            "// @generated by insist/branding/apply.py from insist/brands/zz/brand.json.",
            "// Do not edit: run `python3 insist/branding/apply.py <brand>`.",
            "",
            'pub const BRAND_ID: &str = "zz";',
            'pub const APP_NAME: &str = "ZzApp";',
            'pub const QS_APP_NAME: &str = "ZzQuick";',
            'pub const RENDEZVOUS_SERVER: &str = "zz-id.example.test";',
            'pub const RS_PUB_KEY: &str = "%s";' % ZZ_KEY,
            'pub const API_SERVER: &str = "https://zz-api.example.test:8443/sub";',
            'pub const VERSION_CHECK_URL: &str = "https://zz-api.example.test:8443/sub/api/version/latest";',
            'pub const UPDATE_HOST: &str = "zz-upd.example.test";',
            'pub const UPDATE_ORIGIN_SLASH: &str = "https://zz-upd.example.test/";',
            'pub const UPDATE_DOWNLOAD_PREFIX: &str = "https://zz-upd.example.test/updates/releases/download/";',
            'pub const UPDATE_PACKAGE_ID: &str = "zz.pkg";',
            'pub const UPDATE_FILE_PREFIX: &str = "ZzApp-";',
            'pub const WIN_STAGING_DIR: &str = "ZzStage";',
            "",
        ]))

    def test_generated_dart(self):
        self.apply_ok("zz")
        self.assertEqual(text_of(self.root, apply.BRAND_DART), "\n".join([
            "// GENERATED by insist/branding/apply.py from insist/brands/zz/brand.json.",
            "// Do not edit: run `python3 insist/branding/apply.py <brand>`.",
            "",
            "const String kBrandId = 'zz';",
            "const String kBrandHomeUrl = 'https://zz-home.example.test/x/';",
            "const String kBrandHomeHost = 'zz-home.example.test';",
            "const String kBrandReleaseTagUrlPrefix = 'https://zz-upd.example.test/updates/releases/tag/';",
            "",
        ]))

    def test_generated_json(self):
        self.apply_ok("zz")
        text = text_of(self.root, apply.CLIENT_JSON)
        document = json.loads(text)
        self.assertEqual(document, {
            "override-settings": {
                "custom-rendezvous-server": "zz-id.example.test",
                "relay-server": "zz-relay.example.test",
                "api-server": "https://zz-api.example.test:8443/sub",
                "key": ZZ_KEY,
                "hide-server-settings": "Y",
                "hide-powered-by-me": "Y",
            },
            "default-settings": {
                "allow-auto-update": "Y",
                "enable-check-update": "Y",
                "enable-lan-discovery": "N",
            },
        })
        self.assertEqual(list(document), ["override-settings", "default-settings"])
        self.assertEqual(text, json.dumps(document, indent=2, ensure_ascii=False) + "\n")
        self.assertNotIn("app-name", text)

    def test_derived_values(self):
        brand = apply.load_brand("zz", self.root)
        raw = (self.root / apply.BRANDS_DIR / "zz" / "brand.json").read_bytes()
        self.assertEqual(brand["derived"], {
            "app_lower": "zzapp",
            "version_check_url": "https://zz-api.example.test:8443/sub/api/version/latest",
            "update_host": "zz-upd.example.test",
            "update_origin_slash": "https://zz-upd.example.test/",
            "download_prefix": "https://zz-upd.example.test/updates/releases/download/",
            "release_tag_prefix": "https://zz-upd.example.test/updates/releases/tag/",
            "home_host": "zz-home.example.test",
            "qs_signed": "insist/editions/zz-quick.custom.txt",
            "brand_sha256": hashlib.sha256(raw).hexdigest(),
            "msi_upgrade_code": "44859565-538c-519c-8c2c-45ee19bf016a",
        })
        (self.root / apply.BRANDS_DIR / "zz" / "brand.json").write_bytes(raw.replace(b"\n", b"\r\n"))
        self.assertEqual(apply.load_brand("zz", self.root)["derived"]["brand_sha256"], hashlib.sha256(raw).hexdigest())

    def test_icons_are_copied_verbatim(self):
        self.apply_ok("zz")
        icons = self.root / apply.BRANDS_DIR / "zz" / "icons"
        for relative in apply.ICON_TARGETS:
            self.assertEqual((self.root / relative).read_bytes(), (icons / relative).read_bytes(), relative)

    def test_plan_api(self):
        planned = apply.plan("zz", self.root)
        self.assertEqual(list(planned), list(apply.TEXT_FILES + apply.ICON_TARGETS + apply.OPTIONAL_ICON_TARGETS))
        for relative in apply.TEXT_FILES:
            self.assertIsInstance(planned[relative], str)
            self.assertNotIn("\r", planned[relative])
        for relative in apply.ICON_TARGETS:
            self.assertIsInstance(planned[relative], bytes)
        for relative in apply.OPTIONAL_ICON_TARGETS:
            self.assertIsNone(planned[relative])
        self.assertEqual(len(apply.TEXT_FILES), 14)
        self.assertEqual(sorted(set(rule[1] for rule in apply.RULES)), sorted(apply.PATCHED_FILES))
        self.assertEqual(len(apply.RULES), 22)


class RoundTrip(Case):
    def test_round_trip_is_byte_identical(self):
        self.assertEqual(apply.diff("insist", self.root), [])
        start = snapshot(self.root)
        self.apply_ok("zz")
        self.assertEqual(apply.current_brand(self.root), "zz")
        self.assertEqual(apply.diff("zz", self.root), [])
        self.assertNotEqual(snapshot(self.root), start)
        self.assertEqual(len(apply.diff("insist", self.root)), 14 + 54 + HOME_LOGOS_IN_TREE)
        self.apply_ok("insist")
        self.assertEqual(snapshot(self.root), start)

    def test_applying_twice_is_idempotent(self):
        self.apply_ok("zz")
        first = snapshot(self.root)
        times = {item: item.stat().st_mtime_ns for item in self.root.rglob("*") if item.is_file()}
        out = self.apply_ok("zz")
        self.assertIn("0 archivo(s)", out)
        self.assertEqual(apply.apply_brand("zz", self.root), [])
        self.assertEqual(snapshot(self.root), first)
        self.assertEqual({item: item.stat().st_mtime_ns for item in self.root.rglob("*") if item.is_file()}, times)

    def test_file_modes_are_preserved(self):
        os.chmod(str(self.root / apply.RUNNER_RC), 0o755)
        os.chmod(str(self.root / apply.ICON_TARGETS[0]), 0o600)
        start = snapshot(self.root)
        self.apply_ok("zz")
        self.assertEqual((self.root / apply.RUNNER_RC).stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.root / apply.ICON_TARGETS[0]).stat().st_mode & 0o777, 0o600)
        self.apply_ok("insist")
        self.assertEqual(snapshot(self.root), start)

    def test_crlf_checkout(self):
        to_crlf(self.root)
        for relative in apply.TEXT_FILES:
            self.assertIn(b"\r\n", (self.root / relative).read_bytes(), relative)
        self.assertEqual(apply.diff("insist", self.root), [])
        self.assertEqual(apply.current_brand(self.root), "insist")
        start = snapshot(self.root)
        self.apply_ok("zz")                                # todas las reglas coinciden su número exacto
        self.assertEqual(apply.diff("zz", self.root), [])
        for relative in apply.TEXT_FILES:
            data = (self.root / relative).read_bytes()
            self.assertEqual(data.count(b"\n"), data.count(b"\r\n"), relative)
            self.assertNotIn(b"\r\r", data, relative)
        self.assertIn('VALUE "CompanyName", "ZZ Windows Co" "\\0"', stripped_lines(self.root, apply.RUNNER_RC))
        self.assertIn('android:label="Zz Display Input"', stripped_lines(self.root, apply.ANDROID_MANIFEST))
        self.assertIn("<string>Zz Display</string>", stripped_lines(self.root, apply.INFO_PLIST))
        self.assertEqual(apply.scan_leftovers("zz", self.root), [])
        self.apply_ok("insist")
        self.assertEqual(snapshot(self.root), start)

    def test_new_file_is_written_with_lf(self):
        to_crlf(self.root)
        (self.root / apply.BRAND_RS).unlink()
        (self.root / apply.BRAND_DART).unlink()
        self.assertEqual(sorted(apply.diff("insist", self.root)), sorted([apply.BRAND_RS, apply.BRAND_DART]))
        self.apply_ok("insist")
        self.assertNotIn(b"\r", (self.root / apply.BRAND_RS).read_bytes())
        self.assertNotIn(b"\r", (self.root / apply.BRAND_DART).read_bytes())

    def test_optional_home_logos(self):
        logos = [self.root / relative for relative in apply.OPTIONAL_ICON_TARGETS]
        for logo in logos:
            logo.write_bytes(b"resto")
        self.assertTrue(set(apply.OPTIONAL_ICON_TARGETS) <= set(apply.diff("insist", self.root)))
        self.apply_ok("zz")                                # la marca no los trae: se borran
        for logo in logos:
            self.assertFalse(logo.exists())
        # Una marca que sí los trae: se copian; al volver a una que no, se borran.
        icons = self.root / apply.BRANDS_DIR / "zz" / "icons"
        for index, relative in enumerate(apply.OPTIONAL_ICON_TARGETS):
            (icons / relative).parent.mkdir(parents=True, exist_ok=True)
            (icons / relative).write_bytes(b"logo-%d" % index)
        write_brand(self.root, changed(ZZ, "icons.home_logo", True))
        self.apply_ok("zz")
        self.assertEqual([logo.read_bytes() for logo in logos], [b"logo-0", b"logo-1"])
        # Al volver a insist queda lo que diga su marca: sus logotipos, o ninguno.
        self.apply_ok("insist")
        insist_icons = self.root / apply.BRANDS_DIR / "insist" / "icons"
        for logo, relative in zip(logos, apply.OPTIONAL_ICON_TARGETS):
            if (insist_icons / relative).is_file():
                self.assertEqual(logo.read_bytes(), (insist_icons / relative).read_bytes())
            else:
                self.assertFalse(logo.exists())
        # home_logo = true sin los archivos en el juego: icono ausente.
        (icons / apply.OPTIONAL_ICON_TARGETS[1]).unlink()
        code, _, err = self.run_cli("zz")
        self.assertEqual(code, 2)
        self.assertIn(apply.OPTIONAL_ICON_TARGETS[1], err)


class IconStamp(Case):
    def test_stale_icon_set_is_detected(self):
        brand_id = apply.brand_ids(REPO)[0]
        folder = self.root / apply.BRANDS_DIR / brand_id
        self.assertIsNone(apply.stale_icons(brand_id, self.root))
        # Los finales de línea del maestro no cuentan (en Windows se descargan con CRLF).
        master = folder / "masters" / (apply.ICON_MASTERS[0] + ".svg")
        original = master.read_bytes()
        master.write_bytes(original.replace(b"\n", b"\r\n"))
        self.assertIsNone(apply.stale_icons(brand_id, self.root))
        # Un maestro distinto, un maestro ausente, otra paleta o un juego sin huella: caducado.
        master.write_bytes(original + b"<!-- otro -->\n")
        self.assertIn("no corresponde", apply.stale_icons(brand_id, self.root))
        master.unlink()
        with self.assertRaises(apply.BrandError):
            apply.stale_icons(brand_id, self.root)
        master.write_bytes(original)
        self.assertIsNone(apply.stale_icons(brand_id, self.root))
        document = json.loads((folder / "brand.json").read_bytes().decode("utf-8"))
        write_brand(self.root, changed(document, "icons.accent", "#0A0B0C"))
        self.assertIn("no corresponde", apply.stale_icons(brand_id, self.root))
        write_brand(self.root, document)
        self.assertIsNone(apply.stale_icons(brand_id, self.root))
        (folder / "icons" / apply.ICONS_STAMP).unlink()
        self.assertIn(apply.ICONS_STAMP, apply.stale_icons(brand_id, self.root))


class Failures(Case):
    def test_missing_or_repeated_anchor_is_exit_2_and_writes_nothing(self):
        for rule, relative, pattern, count in apply.RULES:
            path = self.root / relative
            original = path.read_bytes()
            text = original.decode("utf-8")
            match = re.search(pattern, text)
            self.assertIsNotNone(match, rule)
            self.assertEqual(len(re.findall(pattern, text)), count, rule)
            broken = {
                "ausente": text[:match.start()] + text[match.end():],
                "repetida": text + "\n" + match.group(0) + "\n",
            }
            for kind, content in broken.items():
                with self.subTest(rule=rule, kind=kind):
                    path.write_bytes(content.encode("utf-8"))
                    start = snapshot(self.root)
                    code, _, err = self.run_cli("zz")
                    self.assertEqual(code, 2)
                    self.assertIn("regla %s " % rule, err)
                    self.assertEqual(snapshot(self.root), start)
                    with self.assertRaises(apply.BrandError):
                        apply.diff("zz", self.root)
                    self.assertEqual(self.run_cli("zz", "--check")[0], 2)
            path.write_bytes(original)
        self.assertEqual(self.run_cli("zz")[0], 0)

    def test_missing_icon_is_exit_2_and_writes_nothing(self):
        icons = self.root / apply.BRANDS_DIR / "zz" / "icons"
        for relative in (apply.ICON_TARGETS[0], apply.ICON_TARGETS[-1], apply.SCITER_ICONS[0], apply.SCITER_ICONS[1]):
            with self.subTest(icon=relative):
                saved = (icons / relative).read_bytes()
                (icons / relative).unlink()
                start = snapshot(self.root)
                code, _, err = self.run_cli("zz")
                self.assertEqual(code, 2)
                self.assertIn(relative, err)
                self.assertEqual(snapshot(self.root), start)
                (icons / relative).write_bytes(saved)
        (icons / apply.SCITER_ICONS[0]).write_bytes(b"no es un png")
        self.assertEqual(self.run_cli("zz")[0], 2)

    def test_missing_managed_file_is_exit_2(self):
        (self.root / apply.INFO_PLIST).unlink()
        code, _, err = self.run_cli("zz")
        self.assertEqual(code, 2)
        self.assertIn(apply.INFO_PLIST, err)

    def test_interrupted_apply_leaves_no_brand_applied(self):
        # Un fallo de escritura a medias: el árbol no puede pasar por ninguna marca.
        start = snapshot(self.root)
        real_write = apply._write_bytes

        def failing_write(path, data):
            if Path(path) == self.root / apply.RUNNER_RC:
                raise PermissionError(13, "sin permiso", str(path))
            real_write(path, data)

        with mock.patch.object(apply, "_write_bytes", side_effect=failing_write):
            code, _, err = self.run_cli("zz")
        self.assertEqual(code, 2)
        self.assertIn("sin permiso", err)
        self.assertEqual(text_of(self.root, apply.BRAND_RS), apply.PENDING_MARKER)
        self.assertEqual(self.run_cli("--current")[0], 2)
        for brand_id in ("zz", "insist"):
            self.assertEqual(self.run_cli(brand_id, "--manifest", self.tmp / "m.json", self.root / apply.RUNNER_RC)[0], 2)
            self.assertIn(apply.BRAND_RS, apply.diff(brand_id, self.root))
        self.assertFalse((self.tmp / "m.json").exists())
        # Repetir la aplicación lo arregla, y la ida y vuelta sigue siendo exacta.
        self.apply_ok("zz")
        self.assertEqual(apply.current_brand(self.root), "zz")
        self.assertEqual(apply.diff("zz", self.root), [])
        self.apply_ok("insist")
        self.assertEqual(snapshot(self.root), start)

    def test_bad_usage_is_exit_2(self):
        start = snapshot(self.root)
        for argv in (["../zz"], ["ZZ"], ["z"], ["zz/../insist"], ["nope"], [], ["zz", "--check", "--show"],
                     ["zz", "--check", "--github-env"], ["zz", "--manifest", "solo-salida"], ["--current", "zz"],
                     ["zz", "--opcion-desconocida"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_cli(*argv)[0], 2)
        with mock.patch.dict(os.environ):
            os.environ.pop("GITHUB_ENV", None)
            self.assertEqual(self.run_cli("zz", "--github-env")[0], 2)
        self.assertEqual(snapshot(self.root), start)

    def test_invalid_id_never_reaches_the_filesystem(self):
        for bad in ("../zz", "zz/x", "ZZ", "", "a" * 17, "zz\n"):
            with self.subTest(brand_id=bad):
                with mock.patch.object(Path, "is_file", side_effect=AssertionError("acceso a disco")), \
                        mock.patch.object(Path, "read_bytes", side_effect=AssertionError("acceso a disco")):
                    for function in (apply.load_brand, apply.plan, apply.diff, apply.scan_leftovers):
                        with self.assertRaises(apply.BrandError):
                            function(bad, self.root)


class Schema(Case):
    def rejected(self, document, raw=None):
        write_brand(self.root, document, raw, folder="zz")
        with self.assertRaises(apply.BrandError):
            apply.load_brand("zz", self.root)
        with self.assertRaises(apply.BrandError):
            apply.validate_all(self.root)

    def test_baseline_is_valid(self):
        apply.validate_all(self.root)
        self.assertEqual(apply.load_brand("zz", self.root)["display_name"], "Zz Display")

    def test_bad_values_are_rejected(self):
        long_host = ".".join(["a" * 60] * 4) + ".example.test"
        cases = [
            ("company", "@ZZ"), ("company", "ZZ\nCo"), ("company", "ZZ Co\n"), ("company", "ZZ Co "),
            ("company", "ZZ  Co"), ("company", 'ZZ "Co"'), ("company", "ZZ $Co"), ("company", "ZZ <Co>"),
            ("company", "ZZ & Co"), ("company", "ZZ\\Co"), ("company", "ZZ'Co"), ("company", "Z" * 61),
            ("company", ""), ("company", " ZZ"), ("company", "ZZ‮Co"), ("company", "ZZ\tCo"),
            ("company", "ZZ Có"), ("company", 7), ("company", None),
            ("display_name", "Z" * 41), ("display_name", "Zz\r\nDisplay"), ("display_name", "Zz@Display"),
            ("description", "Z" * 61), ("description", "Zz `x`"), ("panel_title", "Z" * 61), ("panel_title", "Zz;"),
            ("app_name", "CON"), ("app_name", "Aux"), ("app_name", "RDAPPNAM"), ("app_name", "Com1"),
            ("app_name", "lpt9"), ("app_name", "MyRustDeskApp"), ("app_name", "Zz"), ("app_name", "1ZzApp"),
            ("app_name", "Zz App"), ("app_name", "Zz-App"), ("app_name", "Zé" + "App"), ("app_name", "Z" * 33),
            ("quicksupport.app_name", "nul"), ("quicksupport.app_name", "ZzRUSTDESK"), ("quicksupport.app_name", "Zz.Quick"),
            ("server.host", "github.com"), ("server.host", "api.github.com"), ("server.host", "x.rustdesk.com"),
            ("server.host", "raw.githubusercontent.com"), ("server.host", "ZZ.example.test"), ("server.host", "localhost"),
            ("server.host", "zz_id.example.test"), ("server.host", "-zz.example.test"), ("server.host", "zz.example.test."),
            ("server.host", "zz.example.t3st"), ("server.host", "10.0.0.1"), ("server.host", long_host),
            ("server.host", "zz.example.test:21116"), ("server.host", "zz.example.test\n"),
            ("server.relay", "rustdesk.com"), ("server.relay", "https://zz-relay.example.test"),
            ("server.key", ZZ_KEY[:-1]), ("server.key", ZZ_KEY[:-2] + "=="), ("server.key", ZZ_KEY[:-2] + "h="),
            ("server.key", "*" * 43 + "="), ("server.key", ZZ_KEY + "\n"), ("server.key", ""),
            ("server.api", "http://zz-api.example.test"), ("server.api", "https://zz-api.example.test/"),
            ("server.api", "https://zz-api.example.test/sub/"), ("server.api", "https://zz-api.example.test?x=1"),
            ("server.api", "https://zz-api.example.test/a b"), ("server.api", "https://zz-api.example.test:0"),
            ("server.api", "https://zz-api.example.test:70000"), ("server.api", "https://user@zz-api.example.test"),
            ("server.api", "https://api.github.com"), ("server.api", "zz-api.example.test"),
            ("server.api", "https://zz-api.example.test/../x"), ("server.api", "https://ZZ-api.example.test"),
            ("update.base_url", "https://zz-upd.example.test/other"), ("update.base_url", "https://zz-upd.example.test/updates/"),
            ("update.base_url", "https://zz-upd.example.test"), ("update.base_url", "https://zz-upd.example.test/sub/updates"),
            ("update.base_url", "http://zz-upd.example.test/updates"), ("update.base_url", "https://zz-upd.example.test:8443/updates"),
            ("update.base_url", "https://github.com/updates"), ("update.base_url", "https://objects.githubusercontent.com/updates"),
            ("update.package_id", ".zz"), ("update.package_id", "zz/pkg"), ("update.package_id", "z" * 64),
            ("update.package_id", ""), ("update.package_id", "zz pkg"),
            ("home_url", "https://zz-home.example.test"), ("home_url", "https://zz-home.example.test/x"),
            ("home_url", "http://zz-home.example.test/"), ("home_url", "https://rustdesk.com/"),
            ("home_url", "https://zz-home.example.test/x/?a=1"), ("home_url", "https://zz-home.example.test//"),
            ("home_url", "https://zz-home.example.test/a$b/"), ("home_url", "https://zz-home.example.test/../"),
            ("home_url", "https://zz-home.example.test/x/./"), ("home_url", "https://zz-home.example.test/x/.../y/"),
            ("android.application_id", "Zz.example.app"), ("android.application_id", "zzapp"),
            ("android.application_id", "zz.1example"), ("android.application_id", "zz.example.rustdesk"),
            ("android.application_id", "zz." + "a" * 100), ("android.application_id", "zz.example-app"),
            ("windows.company_name", "ZZ @ Co"), ("windows.company_name", "Z" * 61),
            ("windows.staging_dir", "Zz Stage"), ("windows.staging_dir", ""), ("windows.staging_dir", "Zz/Stage"),
            ("windows.staging_dir", "a..b"), ("windows.staging_dir", "Z" * 33),
            ("windows.staging_dir", "NUL"), ("windows.staging_dir", "Com1"), ("windows.staging_dir", "aux"),
            ("quicksupport.profile", "insist/editions/../zz.json"), ("quicksupport.profile", "../insist/editions/zz.json"),
            ("quicksupport.profile", "/insist/editions/zz.json"), ("quicksupport.profile", "insist/editions/zz.JSON"),
            ("quicksupport.profile", "insist/editions/sub/zz.json"), ("quicksupport.profile", "insist/editions/zz.custom.txt"),
            ("quicksupport.profile", "insist/editions/.json"), ("quicksupport.profile", "insist\\editions\\zz.json"),
            ("icons.ink", "#12345"), ("icons.tile", "red"), ("icons.paper", "#GGGGGG"), ("icons.accent", "010203"),
            ("icons.accent", None), ("icons.home_logo", 1), ("icons.home_logo", "false"), ("icons.home_logo", None),
            ("provisional", ["update", "server"]), ("provisional", ["server", "server"]), ("provisional", ["otro"]),
            ("provisional", "server"), ("provisional", None), ("provisional", [1]),
            ("schema", True), ("schema", "1"), ("schema", 2), ("schema", 1.0), ("schema", 0),
            ("id", "yy"), ("id", "Zz"), ("id", "z"),
            ("server", "zz-id.example.test"), ("icons", []), ("update", None),
        ]
        for path, value in cases:
            with self.subTest(key=path, value=value):
                self.rejected(changed(ZZ, path, value))

    def test_unknown_missing_and_reordered_keys_are_rejected(self):
        documents = []
        extra = copy.deepcopy(ZZ)
        extra["extra"] = "x"
        documents.append(extra)
        nested = copy.deepcopy(ZZ)
        nested["server"]["port"] = "21116"
        documents.append(nested)
        named = copy.deepcopy(ZZ)
        named["override-settings"] = {"app-name": "Otro"}
        documents.append(named)
        for key in apply.TOP_KEYS:
            missing = copy.deepcopy(ZZ)
            del missing[key]
            documents.append(missing)
        for section, keys in apply.SECTION_KEYS.items():
            for key in keys:
                missing = copy.deepcopy(ZZ)
                del missing[section][key]
                documents.append(missing)
        reordered = {key: ZZ[key] for key in reversed(list(ZZ))}
        documents.append(reordered)
        swapped = copy.deepcopy(ZZ)
        swapped["server"] = {key: ZZ["server"][key] for key in ("relay", "host", "key", "api")}
        documents.append(swapped)
        for index, document in enumerate(documents):
            with self.subTest(index=index):
                self.rejected(document)

    def test_non_canonical_files_are_rejected(self):
        good = canonical(ZZ)
        raws = {
            "sangría": (json.dumps(ZZ, indent=4, ensure_ascii=False) + "\n").encode("utf-8"),
            "ascii": (json.dumps(ZZ, indent=2) + "\n").encode("utf-8"),
            "sin salto final": good[:-1],
            "clave repetida": good.replace(b'  "id": "zz",\n', b'  "id": "zz",\n  "id": "zz",\n'),
            "bom": b"\xef\xbb\xbf" + good,
            "latin-1": good.decode("utf-8").encode("latin-1"),
            "no es json": b"{",
            "lista": b"[]\n",
            "constante": good.replace(b'"schema": 1', b'"schema": NaN'),
        }
        for name, raw in raws.items():
            with self.subTest(name=name):
                self.rejected(ZZ, raw)
        write_brand(self.root, ZZ)
        apply.validate_all(self.root)

    def test_folder_must_match_id_and_hold_a_brand(self):
        write_brand(self.root, YY)
        apply.validate_all(self.root)
        write_brand(self.root, YY, folder="otra")
        with self.assertRaises(apply.BrandError):
            apply.validate_all(self.root)
        shutil.rmtree(str(self.root / apply.BRANDS_DIR / "otra"))
        (self.root / apply.BRANDS_DIR / "vacia").mkdir()
        with self.assertRaises(apply.BrandError):
            apply.validate_all(self.root)
        (self.root / apply.BRANDS_DIR / "vacia").rmdir()
        (self.root / apply.BRANDS_DIR / "Mal Nombre").mkdir()
        with self.assertRaises(apply.BrandError):
            apply.validate_all(self.root)

    def test_values_must_be_unique_across_brands(self):
        write_brand(self.root, YY)
        apply.validate_all(self.root)
        self.assertEqual(apply.brand_ids(self.root), sorted(set(apply.brand_ids(REPO)) | {"yy", "zz"}))
        duplicates = [
            ("app_name", "zzAPP"),                              # solo cambia la grafía
            ("app_name", "ZZQUICK"),                            # el QuickSupport de otra marca
            ("quicksupport.app_name", "ZZAPP"),
            ("quicksupport.app_name", "zzquick"),
            ("quicksupport.app_name", "YYAPP"),                 # igual que su propia edición completa
            ("server.key", ZZ_KEY),
            ("update.base_url", ZZ["update"]["base_url"]),
            ("update.package_id", ZZ["update"]["package_id"]),
            ("android.application_id", ZZ["android"]["application_id"]),
            ("windows.staging_dir", "ZZSTAGE"),
            ("quicksupport.profile", ZZ["quicksupport"]["profile"]),     # un perfil lleva un solo app-name
        ]
        for path, value in duplicates:
            with self.subTest(key=path, value=value):
                write_brand(self.root, changed(YY, path, value))
                with self.assertRaises(apply.BrandError):
                    apply.validate_all(self.root)
                self.assertEqual(self.run_cli("zz")[0], 2)
                self.assertEqual(self.run_cli("zz", "--show")[0], 2)
        # Lo que no tiene por qué ser único sí puede repetirse.
        shared = changed(changed(YY, "company", ZZ["company"]), "server.host", ZZ["server"]["host"])
        write_brand(self.root, shared)
        apply.validate_all(self.root)


class Cli(Case):
    def test_github_env_is_utf8_whatever_the_locale(self):
        accented = changed(changed(ZZ, "display_name", "Zz Visión"), "windows.company_name", "ZZ Compañía")
        for name, document, company, display in (("ascii", ZZ, "ZZ Windows Co", "Zz Display"),
                                                 ("acentos", accented, "ZZ Compañía", "Zz Visión")):
            with self.subTest(name=name):
                write_brand(self.root, document)
                target = self.tmp / ("github-env-" + name)
                target.write_bytes(b"PREVIA=1\n")
                environ = {key: value for key, value in os.environ.items()
                           if not key.startswith(("LC_", "PYTHON")) and key != "LANG"}
                environ.update({"PYTHONUTF8": "0", "LC_ALL": "C", "GITHUB_ENV": str(target),
                                "PYTHONDONTWRITEBYTECODE": "1"})
                done = subprocess.run([sys.executable, str(HERE / "apply.py"), "zz", "--github-env",
                                       "--root", str(self.root)],
                                      env=environ, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
                data = target.read_bytes()
                self.assertIn(b"BRAND_COMPANY=" + company.encode("utf-8") + b"\n", data)
                self.assertIn(b"BRAND_DISPLAY_NAME=" + display.encode("utf-8") + b"\n", data)
                self.assertEqual(data, (
                    "PREVIA=1\n"
                    "BRAND_ID=zz\n"
                    "BRAND_APP_NAME=ZzApp\n"
                    "BRAND_DISPLAY_NAME=%s\n"
                    "BRAND_COMPANY=%s\n"
                    "BRAND_SERVER_HOST=zz-id.example.test\n"
                    "BRAND_QS_APP_NAME=ZzQuick\n"
                    "BRAND_QS_PROFILE=insist/editions/zz-quick.json\n"
                    "BRAND_QS_SIGNED=insist/editions/zz-quick.custom.txt\n" % (display, company)).encode("utf-8"))
                self.assertNotIn(b"\r", data)
                self.assertIn("ZZ Compañía (Test)", done.stdout.decode("utf-8"))
                self.assertIn('VALUE "CompanyName", "%s" "\\0"' % company, stripped_lines(self.root, apply.RUNNER_RC))
                self.assertIn('VALUE "FileDescription", "Zz Descripción" "\\0"', stripped_lines(self.root, apply.RUNNER_RC))
        self.assertEqual(apply.GITHUB_ENV_NAMES, (
            "BRAND_ID", "BRAND_APP_NAME", "BRAND_DISPLAY_NAME", "BRAND_COMPANY", "BRAND_SERVER_HOST",
            "BRAND_QS_APP_NAME", "BRAND_QS_PROFILE", "BRAND_QS_SIGNED"))

    def test_check_lists_differences_and_writes_nothing(self):
        start = snapshot(self.root)
        self.assertEqual(self.run_cli("insist", "--check"), (0, "", ""))
        code, out, _ = self.run_cli("zz", "--check")
        self.assertEqual(code, 1)
        self.assertEqual(out.split(), apply.diff("zz", self.root))
        self.assertEqual(len(out.split()), 14 + 54 + HOME_LOGOS_IN_TREE)
        self.assertEqual(snapshot(self.root), start)
        self.apply_ok("zz")
        self.assertEqual(self.run_cli("zz", "--check")[0], 0)
        (self.root / apply.ICON_TARGETS[3]).write_bytes(b"otro")
        self.assertEqual(self.run_cli("zz", "--check")[:2], (1, apply.ICON_TARGETS[3] + "\n"))

    def test_show_prints_the_table_and_writes_nothing(self):
        start = snapshot(self.root)
        code, out, err = self.run_cli("zz", "--show")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(snapshot(self.root), start)
        lines = out.splitlines()
        self.assertEqual(lines[:2], ["| Campo | Valor |", "|---|---|"])
        self.assertTrue(all(line.startswith("| ") and line.endswith("` |") for line in lines[2:]))
        brand = apply.load_brand("zz", self.root)
        for value in ("zz", brand["derived"]["brand_sha256"], "ninguno", "ZZ Compañía (Test)", "ZzApp", "Zz Display",
                      "Zz Descripción", "ZZ Windows Co", "zz-id.example.test", "zz-relay.example.test", ZZ_KEY,
                      "https://zz-api.example.test:8443/sub", "https://zz-api.example.test:8443/sub/api/version/latest",
                      "https://zz-upd.example.test/updates", "zz.pkg", "https://zz-home.example.test/x/",
                      "zz.example.app", "ZzStage", "ZzQuick", "insist/editions/zz-quick.json"):
            self.assertEqual(sum(1 for line in lines if line.endswith("| `%s` |" % value)), 1, value)

    def test_provisional_brands(self):
        write_brand(self.root, changed(ZZ, "provisional", ["api", "update"]))
        start = snapshot(self.root)
        for argv in (["zz", "--no-provisional"], ["zz", "--show", "--no-provisional"]):
            code, out, err = self.run_cli(*argv)
            self.assertEqual((code, out), (3, ""))
            self.assertIn("api, update", err)
        self.assertEqual(snapshot(self.root), start)
        code, out, err = self.run_cli("zz", "--show")
        self.assertEqual(code, 0)
        self.assertIn("aviso", err)
        self.assertIn("| Valores provisionales | `api, update` |", out)
        code, _, err = self.run_cli("zz")
        self.assertEqual(code, 0)
        self.assertIn("aviso", err)
        self.assertEqual(apply.current_brand(self.root), "zz")
        self.assertEqual(self.run_cli("insist", "--no-provisional")[0], 0)

    def test_current_and_list(self):
        self.assertEqual(self.run_cli("--current"), (0, "insist\n", ""))
        self.apply_ok("zz")
        self.assertEqual(self.run_cli("--current"), (0, "zz\n", ""))
        self.assertEqual(self.run_cli("--list"), (0, "".join(item + "\n" for item in apply.brand_ids(self.root)), ""))
        self.assertIn("zz", apply.brand_ids(self.root))
        self.assertIn("insist", apply.brand_ids(self.root))
        (self.root / apply.BRAND_RS).unlink()
        self.assertEqual(self.run_cli("--current")[0], 2)

    def test_manifest(self):
        installers = self.tmp / "SignOutput"
        installers.mkdir()
        contents = {"ZzApp-1.2.3-x86_64.exe": b"exe" * 1000, "ZzApp-1.2.3-x86_64.msi": b"msi",
                    "ZzQuick-1.2.3-x86_64.exe": b""}
        for name, data in contents.items():
            (installers / name).write_bytes(data)
        files = [installers / name for name in contents]
        out = installers / "ZzApp-1.2.3-x86_64.brand.json"

        code, _, err = self.run_cli("zz", "--manifest", out, *files)          # el árbol aún es insist
        self.assertEqual(code, 2)
        self.assertFalse(out.exists())

        write_brand(self.root, changed(ZZ, "provisional", ["update"]))
        self.apply_ok("zz")
        start = snapshot(self.root)
        code, _, err = self.run_cli("zz", "--manifest", out, *files, GITHUB_SHA="0123456789abcdef0123456789abcdef01234567")
        self.assertEqual(code, 0, err)
        self.assertEqual(snapshot(self.root), start)
        document = json.loads(out.read_bytes().decode("utf-8"))
        self.assertEqual(document, {
            "brand": "zz",
            "brand_sha256": hashlib.sha256((self.root / apply.BRANDS_DIR / "zz" / "brand.json").read_bytes()).hexdigest(),
            "commit": "0123456789abcdef0123456789abcdef01234567",
            "files": {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()},
            "provisional": ["update"],
            "schema": 1,
        })
        self.assertEqual(out.read_bytes(), (json.dumps(document, indent=2, sort_keys=True) + "\n").encode("utf-8"))

        with mock.patch.dict(os.environ):
            os.environ.pop("GITHUB_SHA", None)
            self.assertEqual(self.run_cli("zz", "--manifest", out, files[0])[0], 0)
        self.assertEqual(json.loads(out.read_bytes().decode("utf-8"))["commit"], "")
        self.assertEqual(list(json.loads(out.read_bytes().decode("utf-8"))["files"]), [files[0].name])

        self.assertEqual(self.run_cli("zz", "--manifest", out, installers / "no-existe.exe")[0], 2)
        self.assertEqual(self.run_cli("zz", "--manifest", out, installers / "*.msi")[0], 2)
        self.assertEqual(self.run_cli("zz", "--manifest", out, files[0], files[0])[0], 2)
        self.assertEqual(self.run_cli("insist", "--manifest", out, files[0])[0], 2)


class Leftovers(Case):
    def test_no_other_brand_is_left_after_applying(self):
        self.assertEqual(apply.scan_leftovers("insist", self.root), [])
        self.apply_ok("zz")
        self.assertEqual(apply.scan_leftovers("zz", self.root), [])
        # Sin las dos líneas de cabecera, en los doce archivos no queda la marca versionada.
        headers = ("// @generated by insist/branding/apply.py from insist/brands/zz/brand.json.",
                   "// GENERATED by insist/branding/apply.py from insist/brands/zz/brand.json.",
                   "// Do not edit: run `python3 insist/branding/apply.py <brand>`.")
        for relative in apply.TEXT_FILES:
            body = "\n".join(line for line in text_of(self.root, relative).split("\n") if line not in headers)
            self.assertNotRegex(body, "(?i)insist", relative)

    def test_leftovers_of_another_brand_are_reported(self):
        other = apply.load_brand("insist", self.root)
        self.apply_ok("zz")
        planted = {
            apply.STRINGS_XML: other["display_name"],
            apply.MAIN_SERVICE: other["app_name"],
            apply.RUNNER_RC: other["company"],
            apply.BRAND_RS: other["server"]["host"],
            apply.BUILD_GRADLE: other["android"]["application_id"],
            apply.BOOT_RECEIVER: other["quicksupport"]["app_name"],
            apply.INFO_PLIST: "iNsIsT",
        }
        for relative, value in planted.items():
            with self.subTest(file=relative):
                path = self.root / relative
                original = path.read_bytes()
                path.write_bytes(original + ("// resto: %s\n" % value).encode("utf-8"))
                found = apply.scan_leftovers("zz", self.root)
                self.assertTrue(found)
                self.assertTrue(all(item.startswith(relative + ":") for item in found), found)
                self.assertTrue(any(value in item for item in found), found)
                path.write_bytes(original)
        self.assertEqual(apply.scan_leftovers("zz", self.root), [])

    def test_versioned_brand_reports_other_brands_too(self):
        path = self.root / apply.MAIN_SERVICE
        path.write_bytes(path.read_bytes() + b"// resto: ZzApp\n")
        found = apply.scan_leftovers("insist", self.root)
        self.assertEqual(len(found), 1)
        self.assertIn("ZzApp", found[0])
        self.assertIn(apply.MAIN_SERVICE, found[0])

    def test_own_values_do_not_count_as_leftovers(self):
        # Una marca cuyo sitio está en el host de otra: es un valor propio, no un resto.
        other = apply.load_brand("insist", self.root)
        write_brand(self.root, changed(ZZ, "home_url", "https://%s/zz/" % other["server"]["host"]))
        self.apply_ok("zz")
        self.assertIn(other["server"]["host"], text_of(self.root, apply.BRAND_DART))
        self.assertEqual(apply.scan_leftovers("zz", self.root), [])
        # Un valor propio más corto no tapa el resto más largo que lo contiene.
        path = self.root / apply.BOOT_RECEIVER
        path.write_bytes(path.read_bytes() + ("// %s\n" % other["quicksupport"]["app_name"]).encode("utf-8"))
        self.assertTrue(apply.scan_leftovers("zz", self.root))


if __name__ == "__main__":
    unittest.main()
