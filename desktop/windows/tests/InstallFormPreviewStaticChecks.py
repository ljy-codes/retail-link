"""TEST ONLY: read the isolated preview's build/source contracts; never run UI."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
LIMIT = 314572800


def read(path):
    if path.stat().st_size > LIMIT:
        raise ValueError(f"Oversized source refused: {path}")
    return path.read_bytes()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    checks = []

    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        checks.append({"name": name, "passed": True})

    project = HERE / "RetailLink.InstallFormPreview.csproj"
    tree = ET.fromstring(read(project))
    properties = {item.tag: item.text for group in tree.findall("PropertyGroup") for item in group}
    expected = {
        "RootNamespace": "RetailLink.Setup",
        "StartupObject": "RetailLink.Setup.Tests.InstallFormPreview",
        "EnableDefaultCompileItems": "false",
        "ApplicationIcon": "..\\RetailLink.ico",
    }
    check("preview entry, namespace and existing application icon stay explicit", all(properties.get(key) == value for key, value in expected.items()))
    includes = [element.attrib.get("Include") for group in tree.findall("ItemGroup") for element in group.findall("Compile")]
    check("exact preview entry + real Form + test stubs; no production Program or guard", includes == ["InstallFormPreview.cs", "..\\installer\\InstallForm.cs", "InstallFormPreviewStubs.cs"])
    check("no payload embedded in layout preview", not list(tree.iter("EmbeddedResource")))

    stub_path = HERE / "InstallFormPreviewStubs.cs"
    stub = read(stub_path).decode("utf-8")
    code = re.sub(r"//[^\n]*", "", stub)
    check("test stub is clearly labeled", "TEST ONLY" in stub)
    check("Options path initializer is a fake display constant", 'InstallDirectory { get; init; } = Program.PreviewInstallDirectory;' in code)
    check("DefaultInstallDirectory returns only that constant", 'DefaultInstallDirectory() => PreviewInstallDirectory;' in code)
    check("fake path is in the preview-only Temp namespace", 'C:\\Windows\\Temp\\RetailLink-UiPreview-Only\\零售通' in code)
    check("no registry, user folder, environment, process, filesystem or native access in stubs", not re.search(r"Microsoft\.Win32|System\.IO|\b(?:Environment|File|Directory|Registry|Process)\s*\.|GetFolderPath|GetEnvironmentVariable|ReadAll|DllImport|Reflection|ExistingInstallDirectory", code))
    operations = ["ValidateInstallDirectory", "RegisteredInstallDirectory", "Install", "LaunchApplication", "WriteInstallerLog", "InstallerLogPath"]
    for operation in operations:
        check(operation + " is unconditionally disabled", bool(re.search(r"\b" + operation + r"\([^;{}]*\)\s*=>\s*throw Disabled\(nameof\(" + operation + r"\)\);", code)))

    entry_path = HERE / "InstallFormPreview.cs"
    entry = read(entry_path).decode("utf-8")
    check("only the actual Form's read-only preview factory opens UI", 'InstallForm.CreatePreview(state)' in entry and 'Application.Run(form)' in entry and 'new InstallForm(' not in entry)
    form_path = HERE.parent / "installer" / "InstallForm.cs"
    form = read(form_path).decode("utf-8")
    check("actual Form keeps hard guards on install/browse/open", 'if (_previewOnly || _installing || _finished || !ValidateChoice()) return;' in form and 'if (_previewOnly) return;' in form and 'if (_previewOnly || selected.VerifyOnly) return;' in form)
    production_project = HERE.parent / "installer" / "RetailLink.Setup.csproj"
    check("test stubs are outside production project's source directory", not stub_path.is_relative_to(production_project.parent))
    check("production project does not explicitly include test stubs", 'InstallFormPreviewStubs' not in read(production_project).decode("utf-8"))

    files = {}
    for path in [project, stub_path, entry_path, form_path, Path(__file__).resolve()]:
        data = read(path)
        files[str(path)] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    report = {
        "schemaVersion": 1,
        "scope": "test-only build/source isolation; no C# compiler, Windows process or UI invoked",
        "passed": True,
        "checks": checks,
        "files": files,
        "productionOptionsVerifiedByThisStub": False,
        "limitation": "Compile the separate preview on Windows. Stub behavior verifies layout isolation; production defaults and install lifecycle need their separate real tests.",
    }
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(text)
    print(text)


if __name__ == "__main__":
    main()
