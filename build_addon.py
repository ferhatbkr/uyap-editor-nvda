# -*- coding: utf-8 -*-
"""UYAP Doküman Editörü NVDA eklentisi için kurulum paketi (.nvda-addon) oluşturucu."""

import argparse
import hashlib
import pathlib
import py_compile
import re
import sys
import zipfile

ROOT_DIR = pathlib.Path(__file__).resolve().parent
ADDON_DIR = ROOT_DIR / "addon"
MANIFEST_PATH = ADDON_DIR / "manifest.ini"
LICENSE_PATH = ROOT_DIR / "LICENSE"
DEFAULT_DIST_DIR = ROOT_DIR / "dist"

REQUIRED_MANIFEST_KEYS = (
	"name",
	"summary",
	"version",
	"author",
	"minimumNVDAVersion",
	"lastTestedNVDAVersion",
)

IGNORED_DIR_NAMES = {"__pycache__", ".git", ".vscode", ".idea"}
IGNORED_SUFFIXES = (".pyc", ".pyo")
IGNORED_FILE_NAMES = {"Thumbs.db", ".DS_Store"}


def parse_manifest(path: pathlib.Path) -> dict[str, str]:
	"""ConfigObj biçimli manifest.ini dosyasını temel doğrulamayla ayrıştırır."""
	raw_bytes = path.read_bytes()
	if raw_bytes.startswith(b"\xef\xbb\xbf"):
		raise ValueError(f"{path} UTF-8 BOM içermemelidir.")
	text = raw_bytes.decode("utf-8")
	lines = text.splitlines()
	result: dict[str, str] = {}
	i = 0
	while i < len(lines):
		line = lines[i].strip()
		i += 1
		if not line or line.startswith("#") or line.startswith(";"):
			continue
		m = re.match(r"^([A-Za-z0-9_]+)\s*=\s*(.*)$", line)
		if not m:
			continue
		key, val = m.group(1), m.group(2).strip()
		if val.startswith('"""') or val.startswith("'''"):
			quote = val[:3]
			rest = val[3:]
			if rest.endswith(quote) and len(rest) >= 3:
				result[key] = rest[:-3]
			else:
				parts = [rest]
				closed = False
				while i < len(lines):
					nxt = lines[i]
					i += 1
					if nxt.rstrip().endswith(quote):
						parts.append(nxt.rstrip()[:-3])
						closed = True
						break
					parts.append(nxt)
				if not closed:
					raise ValueError(f"Kapanmamış çok satırlı değer: {key}")
				result[key] = "\n".join(parts)
		elif (val.startswith('"') and val.endswith('"')) or (
			val.startswith("'") and val.endswith("'")
		):
			result[key] = val[1:-1]
		else:
			result[key] = val

	missing = [k for k in REQUIRED_MANIFEST_KEYS if not result.get(k, "").strip()]
	if missing:
		raise ValueError(f"manifest.ini içinde eksik zorunlu alanlar: {', '.join(missing)}")
	return result


def validate_addon_tree(manifest: dict[str, str]) -> list[tuple[pathlib.Path, str]]:
	"""Eklenti dosyalarını doğrular, Python dosyalarını derler ve arşiv çiftlerini döndürür."""
	if not ADDON_DIR.is_dir():
		raise FileNotFoundError(f"addon klasörü bulunamadı: {ADDON_DIR}")

	doc_file = manifest.get("docFileName", "").strip()
	if doc_file:
		tr_doc = ADDON_DIR / "doc" / "tr" / doc_file
		if not tr_doc.is_file():
			raise FileNotFoundError(f"Türkçe yardım belgesi bulunamadı: {tr_doc}")

	entries: list[tuple[pathlib.Path, str]] = []
	for path in sorted(ADDON_DIR.rglob("*")):
		if not path.is_file():
			continue
		rel = path.relative_to(ADDON_DIR)
		if any(part in IGNORED_DIR_NAMES for part in rel.parts[:-1]):
			continue
		if path.name in IGNORED_FILE_NAMES or path.suffix.lower() in IGNORED_SUFFIXES:
			continue
		if path.suffix.lower() == ".py":
			py_compile.compile(str(path), doraise=True)
		entries.append((path, rel.as_posix()))

	if LICENSE_PATH.is_file():
		entries.append((LICENSE_PATH, "LICENSE"))

	return entries


def build_package(output_path: pathlib.Path | None = None) -> pathlib.Path:
	"""Doğrulanmış .nvda-addon arşivini oluşturur."""
	if not MANIFEST_PATH.is_file():
		raise FileNotFoundError(f"manifest.ini bulunamadı: {MANIFEST_PATH}")
	manifest = parse_manifest(MANIFEST_PATH)
	entries = validate_addon_tree(manifest)

	if output_path is None:
		DEFAULT_DIST_DIR.mkdir(parents=True, exist_ok=True)
		filename = f"{manifest['name']}-{manifest['version']}.nvda-addon"
		output_path = DEFAULT_DIST_DIR / filename
	else:
		output_path.parent.mkdir(parents=True, exist_ok=True)

	with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
		for src_path, arcname in entries:
			zf.write(src_path, arcname=arcname)

	sha256 = hashlib.sha256(output_path.read_bytes()).hexdigest()
	print(f"Paket oluşturuldu: {output_path}")
	print(f"Boyut: {output_path.stat().st_size} bayt")
	print(f"SHA256: {sha256}")
	print("Arşiv içeriği:")
	for _, arcname in entries:
		print(f"  - {arcname}")
	return output_path


def main(argv: list[str] | None = None) -> int:
	parser = argparse.ArgumentParser(
		description="UYAP Doküman Editörü NVDA eklentisi için .nvda-addon paketi üretir."
	)
	parser.add_argument(
		"--output",
		type=pathlib.Path,
		default=None,
		help="Oluşturulacak .nvda-addon dosya yolu (varsayılan: dist/<name>-<version>.nvda-addon)",
	)
	args = parser.parse_args(argv)
	try:
		build_package(args.output)
	except Exception as exc:
		print(f"HATA: {exc}", file=sys.stderr)
		return 1
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
