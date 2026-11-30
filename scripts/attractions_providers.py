import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass

@dataclass
class Attraction:
  """OSM Attraction representation"""
  id: str
  lat: str
  lon: str
  name: str
  name_en: str
  city: str
  country: str
  wikipedia: str = ""
  wikipedia_lang: str = ""
  wikipedia_title: str = ""
  tourism: str = ""
  opening_hours: str = ""
  wikidata: str = ""
  description: str = ""
  source_links: str = ""

  def __repr__(self): 
    return (
      f"name: {self.name}, name_en: {self.name_en}, latitude: {self.lat}, longtitude: {self.lon}, "
      f"wikipedia: {self.wikipedia}, wikipedia_lang: {self.wikipedia_lang}, "
      f"wikipedia_title: {self.wikipedia_title}, tourism: {self.tourism}, "
      f"opening_hours: {self.opening_hours}, wikidata: {self.wikidata}, "
      f"description: {self.description}, source_links: {self.source_links}"
    )

def _tag_value(node: ET.Element, key: str) -> str:
  for tag in node.iter('tag'):
    if tag.attrib.get('k') == key:
      return (tag.attrib.get('v') or '').strip()
  return ""

def parse_wikipedia_tag(value: str) -> tuple[str, str]:
  """Split an OSM wikipedia tag into language and title on the first colon."""
  raw = (value or "").strip()
  if not raw:
    return "", ""
  lang, separator, title = raw.partition(":")
  if not separator:
    return "", lang
  return lang.strip(), title.strip()

def extract_from_osm(
  root: ET.Element,
  city: str,
  country: str,
  stats: dict[str, int] | None = None,
) -> list[Attraction]:
  attractions = []
  skipped_no_wikipedia = 0
  # Node-only by design: the OSM filter uses n/tourism=..., not nwr/...
  for node in root.findall('node'):
    wikipedia = _tag_value(node, 'wikipedia')
    if not wikipedia:
      skipped_no_wikipedia += 1
      continue
    try:
      name = _tag_value(node, 'name')
      name_en = _tag_value(node, 'name:en')
      if not name or not name_en:
        continue
      wikipedia_lang, wikipedia_title = parse_wikipedia_tag(wikipedia)
      attractions.append(
        Attraction(
          id=f"{node.attrib['id']}",
          lat=node.attrib['lat'],
          lon=node.attrib['lon'],
          name=name,
          name_en=name_en,
          city=city,
          country=country,
          wikipedia=wikipedia,
          wikipedia_lang=wikipedia_lang,
          wikipedia_title=wikipedia_title,
          tourism=_tag_value(node, 'tourism'),
          opening_hours=_tag_value(node, 'opening_hours'),
          wikidata=_tag_value(node, 'wikidata'),
        )
      )
    except KeyError:
      # no required attribute
      continue

  if stats is not None:
    stats['skipped_no_wikipedia'] = skipped_no_wikipedia

  return attractions

if __name__ == "__main__":
  import argparse
  import json

  parser = argparse.ArgumentParser(description=__doc__ or "Extract attractions from OSM XML")
  parser.add_argument("osm_filepath")
  parser.add_argument("--city", default="")
  parser.add_argument("--country", default="")
  args = parser.parse_args()

  tree = ET.parse(args.osm_filepath)
  root = tree.getroot()
  stats = {}
  attractions = extract_from_osm(root, args.city, args.country, stats=stats)
  print(json.dumps(
    {"attractions": [asdict(attraction) for attraction in attractions], **stats},
    ensure_ascii=False,
    indent=2,
  ))
