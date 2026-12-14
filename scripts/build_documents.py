#!/usr/bin/env python3
"""Render official sources with their pinned upstream toolchain; no model API calls."""
import argparse
import hashlib
import json
import re
import subprocess
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git_identity(path):
    commit = subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip()
    if subprocess.run(["git", "-C", str(path), "diff", "--quiet", "HEAD"]).returncode:
        raise SystemExit(f"Tracked source changes in {path}; commit or restore them before building.")
    return commit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", choices=["1.0", "1.1", "1.2", "1.3", "1.4"], default="1.4")
    parser.add_argument("--extensions", default="", help="Comma separated enabled extensions; dependencies are resolved upstream")
    parser.add_argument("--all-extensions", action="store_true", help="Include all published, non-provisional Vulkan extensions as a reference profile")
    parser.add_argument("--output", type=Path, default=ROOT / "data/prepared")
    parser.add_argument("--network", default="host", help="Build-container network, not application network")
    args = parser.parse_args()
    extensions = sorted(set(filter(None, (x.strip() for x in args.extensions.split(",")))))
    if any(not re.fullmatch(r"VK_[A-Za-z0-9_]+", ext) for ext in extensions):
        parser.error("Invalid extension identifier")
    docs = ROOT / "ref/Vulkan-Docs"
    guide = ROOT / "ref/Vulkan-Guide"
    if args.all_extensions:
        if extensions:
            parser.error("Use either --extensions or --all-extensions")
        registry = ET.parse(docs / "xml/vk.xml")
        extensions = sorted(e.attrib["name"] for e in registry.findall("./extensions/extension")
                            if "vulkan" in e.attrib.get("supported", "").split(",")
                            and e.attrib.get("provisional") != "true")
    identities = {"spec": git_identity(docs), "guide": git_identity(guide)}
    image_hash = re.search(r"khronosgroup/docker-images@sha256:[a-f0-9]+", (docs / ".gitlab-ci.yml").read_text()).group()
    image = "docker.io/" + image_hash
    profile_id = args.version + "-" + hashlib.sha256(json.dumps(extensions).encode()).hexdigest()[:12]
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        if manifest["sources"] != identities or manifest["builder_image"] != image:
            raise SystemExit("Existing manifest uses other sources/toolchain. Build into a new --output directory.")
    else:
        manifest = {"format": 1, "sources": identities, "builder_image": image, "profiles": []}
    # Every build writes into a fresh directory. A failed build cannot overwrite published files.
    artifact = "artifacts/" + profile_id + "-" + uuid.uuid4().hex[:12]
    profile_dir = output / artifact
    # A completed manifest is the hand-off to the importer, never a partial build directory.
    profile_dir.mkdir(parents=True, exist_ok=True)
    command = ["podman", "run", "--rm", "--network", args.network,
               "-v", f"{docs}:/source:ro",
               "-v", f"{guide}:/guide:ro", "-v", f"{output}:/output:rw", image]
    targets = ["python3", "./makeSpec", "-version", args.version,
               "-genpath", f"/output/{artifact}/generated"]
    for ext in extensions:
        targets += ["-extension", ext]
    targets += ["html", "NOTEOPTS="]
    subprocess.run(command + ["/bin/bash", "-c", 'cd /source && exec "$@"', "builder", *targets], check=True)
    # Use a generated script with positional, validated arguments; no shell interpolation of names.
    render_guide = '''set -eu
guide_output="$1"
mkdir -p "$guide_output"
cd /guide
find chapters -name '*.adoc' -type f -print0 | while IFS= read -r -d '' file; do
  mkdir -p "$guide_output/$(dirname "$file")"
  asciidoctor --failure-level ERROR -a chapters= -o "$guide_output/${file%.adoc}.html" "$file"
done
'''
    guide_dir = artifact + "/guide"
    subprocess.run(command + ["/bin/bash", "-c", render_guide, "guide-builder", "/output/" + guide_dir], check=True)
    attributes = profile_dir / "generated/specattribs.adoc"
    resolved = sorted(set(re.findall(r"^:(VK_(?:KHR|EXT|[A-Z0-9]+)_[A-Za-z0-9_]+):", attributes.read_text(), re.M)))
    registered = {e.attrib["name"] for e in ET.parse(docs / "xml/vk.xml").findall("./extensions/extension")}
    resolved = sorted(set(resolved) & registered)
    profile = {"id": profile_id, "version": args.version, "extensions": extensions,
               "resolved_extensions": resolved, "html": f"{artifact}/generated/out/html/vkspec.html",
               "reference_only": args.all_extensions,
               "spec_commit": identities["spec"]}
    manifest["profiles"] = [p for p in manifest["profiles"] if p["id"] != profile_id] + [profile]
    default = max(manifest["profiles"], key=lambda p: (tuple(map(int, p["version"].split("."))),
                                                       bool(p.get("reference_only")), -len(p["extensions"])))
    manifest["default_profile"] = default["id"]
    manifest["guide_dir"] = guide_dir
    # Bind rendered bytes to their recorded identity before handing them to the importer.
    paths = [output / p["html"] for p in manifest["profiles"]]
    paths += sorted((output / guide_dir).rglob("*.html"))
    manifest["files"] = {str(p.relative_to(output)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    temp = manifest_path.with_suffix(".tmp")
    temp.write_text(json.dumps(manifest, indent=2) + "\n")
    temp.replace(manifest_path)
    print(f"Prepared profile {profile_id}; manifest: {manifest_path}")


if __name__ == "__main__":
    main()
