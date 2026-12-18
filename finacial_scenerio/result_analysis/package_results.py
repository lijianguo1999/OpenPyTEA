"""Portable report with relative image and workbook links, without raw simulations."""
from paths import TARGET as folder, YEAR
from zipfile import ZipFile, ZIP_DEFLATED


with ZipFile(folder / f"D01-{YEAR}.zip", "w", compression=ZIP_DEFLATED) as archive:
    for pattern in ("dashboard.html", "*.md", "*.json", "figures/*", "excel/*.xlsx"):
        for file in sorted(folder.glob(pattern)):
            archive.write(file, file.relative_to(folder))
with ZipFile(folder / f"D01-{YEAR}.zip") as archive:
    if archive.testzip() is not None:
        raise ValueError("Archive integrity check failed")
