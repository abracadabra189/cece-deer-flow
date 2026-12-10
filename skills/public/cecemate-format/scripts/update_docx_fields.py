"""Update Word indexes using an isolated LibreOffice process and UNO runtime."""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree


def update_with_uno(source: Path, target: Path, port: int) -> None:
    import uno

    context = uno.getComponentContext()
    resolver = context.ServiceManager.createInstanceWithContext(
        "com.sun.star.bridge.UnoUrlResolver", context
    )
    deadline = time.monotonic() + 40
    while True:
        try:
            remote = resolver.resolve(
                f"uno:socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext"
            )
            break
        except Exception:
            if time.monotonic() >= deadline:
                raise RuntimeError("LibreOffice UNO connection timed out") from None
            time.sleep(0.2)
    desktop = remote.ServiceManager.createInstanceWithContext(
        "com.sun.star.frame.Desktop", remote
    )

    def property_value(name, value):
        prop = uno.createUnoStruct("com.sun.star.beans.PropertyValue")
        prop.Name, prop.Value = name, value
        return prop

    document = desktop.loadComponentFromURL(
        source.as_uri(),
        "_blank",
        0,
        (
            property_value("Hidden", True),
            property_value("ReadOnly", False),
            property_value("MacroExecutionMode", 4),
            property_value("UpdateDocMode", 3),
        ),
    )
    if document is None:
        raise RuntimeError("LibreOffice could not load the generated Word document")
    try:
        document.refresh()
        indexes = document.getDocumentIndexes()
        if indexes.getCount() == 0:
            search = document.createSearchDescriptor()
            search.SearchString = "^目录$"
            search.SearchRegularExpression = True
            found = document.findFirst(search)
            if found is None:
                raise RuntimeError("Cannot locate the table of contents heading")
            cursor = document.Text.createTextCursorByRange(found.End)
            cursor.gotoNextParagraph(False)
            index = document.createInstance("com.sun.star.text.ContentIndex")
            index.CreateFromOutline = True
            index.Level = 3
            index.Title = ""
            document.Text.insertTextContent(cursor, index, False)
            indexes = document.getDocumentIndexes()
        for _ in range(2):
            for index in range(indexes.getCount()):
                indexes.getByIndex(index).update()
            document.getTextFields().refresh()
        document.storeToURL(
            target.as_uri(),
            (
                property_value("FilterName", "Office Open XML Text"),
                property_value("Overwrite", True),
            ),
        )
    finally:
        document.close(True)


def update_fields(path: Path) -> None:
    executable = shutil.which("soffice") or shutil.which("libreoffice")
    if not executable:
        raise RuntimeError("更新目录页码缺少 LibreOffice，请先安装")
    candidates = [
        os.environ.get("CECE_UNO_PYTHON"),
        str(Path(executable).parent / "python.exe"),
        "/usr/bin/python3",
        sys.executable,
    ]
    runtime = None
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            probe = subprocess.run(
                [candidate, "-c", "import uno"], capture_output=True, timeout=15
            )
            if probe.returncode == 0:
                runtime = candidate
                break
    if runtime is None:
        raise RuntimeError(
            "更新目录页码缺少 UNO Python，Linux 安装 python3-uno，或配置 CECE_UNO_PYTHON"
        )
    with tempfile.TemporaryDirectory(prefix="cecemate-layout-") as directory:
        root = Path(directory)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        process = subprocess.Popen(
            [
                executable,
                f"-env:UserInstallation={(root / 'profile').as_uri()}",
                "--headless",
                "--norestore",
                f"--accept=socket,host=127.0.0.1,port={port};urp;StarOffice.ServiceManager",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            target = root / "updated.docx"
            result = subprocess.run(
                [
                    runtime,
                    str(Path(__file__).resolve()),
                    str(path.resolve()),
                    str(target),
                    str(port),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            if result.returncode or not target.is_file():
                raise RuntimeError("LibreOffice 更新目录失败：" + result.stderr[-2000:])
            # LibreOffice drops this setting. Preserve cached page numbers and
            # request a refresh when Word repaginates with the reader's fonts.
            namespace = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            with (
                zipfile.ZipFile(target) as original,
                zipfile.ZipFile(root / "final.docx", "w") as final,
            ):
                for entry in original.infolist():
                    data = original.read(entry.filename)
                    if entry.filename == "word/settings.xml":
                        settings = ElementTree.fromstring(data)
                        update = ElementTree.SubElement(
                            settings, f"{{{namespace}}}updateFields"
                        )
                        update.set(f"{{{namespace}}}val", "true")
                        data = ElementTree.tostring(
                            settings, encoding="utf-8", xml_declaration=True
                        )
                    final.writestr(entry, data)
            shutil.copyfile(root / "final.docx", path)
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("port", type=int)
    args = parser.parse_args()
    update_with_uno(args.source, args.target, args.port)
