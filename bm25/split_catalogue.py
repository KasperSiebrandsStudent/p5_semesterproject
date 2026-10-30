from pathlib import Path
from xml.etree import ElementTree as ET

BASE = Path(__file__).parent.parent / "data" / "bm25"
SOURCE_FILE = BASE / "movies_dvb-i.xml"
PARTS = 2


def write_part(part):
    tree = ET.parse(SOURCE_FILE)
    service = tree.getroot().find("./serviceList/service")
    guide = service.find("contentGuide")

    for index, movie in enumerate(guide.findall("movie")):
        if index % PARTS != part:
            guide.remove(movie)

    service.set("id", f"psm{part + 1}")
    service.find("name").text = f"PSM {part + 1}"

    output = BASE / f"psm{part + 1}.xml"
    ET.indent(tree, space="  ")
    tree.write(output, encoding="utf-8", xml_declaration=True)
    print(f"Wrote {output.name} ({len(guide)} movies)")


if __name__ == "__main__":
    for part in range(PARTS):
        write_part(part)