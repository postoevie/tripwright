import unittest
import xml.etree.ElementTree as ET

from scripts.attractions_providers import (
  Attraction,
  extract_from_osm,
  parse_wikipedia_tag,
)


class ExtractFromOsmTests(unittest.TestCase):
  def test_extracts_additional_osm_tags(self):
    root = ET.fromstring("""
      <osm>
        <node id="42" lat="44.8" lon="20.5">
          <tag k="name" v="Железнички музеј Србије" />
          <tag k="name:en" v="Serbian Railway Museum" />
          <tag k="wikipedia" v="sr:Железнички музеј Србије" />
          <tag k="tourism" v="museum" />
          <tag k="opening_hours" v="10:00-18:00" />
          <tag k="wikidata" v="Q123" />
        </node>
      </osm>
    """)

    self.assertEqual(
      extract_from_osm(root, "Belgrade", "Serbia"),
      [
        Attraction(
          id="42",
          lat="44.8",
          lon="20.5",
          name="Железнички музеј Србије",
          name_en="Serbian Railway Museum",
          city="Belgrade",
          country="Serbia",
          wikipedia="sr:Железнички музеј Србије",
          wikipedia_lang="sr",
          wikipedia_title="Железнички музеј Србије",
          tourism="museum",
          opening_hours="10:00-18:00",
          wikidata="Q123",
        )
      ],
    )

  def test_extracts_multiple_nodes_in_order(self):
    root = ET.fromstring("""
      <osm>
        <node id="2" lat="44.9" lon="20.4">
          <tag k="name" v="Second" />
          <tag k="name:en" v="Second EN" />
          <tag k="wikipedia" v="sr:Second" />
        </node>
        <node id="1" lat="44.8" lon="20.5">
          <tag k="name" v="First" />
          <tag k="name:en" v="First EN" />
          <tag k="wikipedia" v="en:First" />
        </node>
      </osm>
    """)

    result = extract_from_osm(root, "Belgrade", "Serbia")

    self.assertEqual([a.id for a in result], ["2", "1"])
    self.assertEqual([a.name for a in result], ["Second", "First"])

  def test_ignores_ways(self):
    root = ET.fromstring("""
      <osm>
        <way id="7">
          <nd ref="42" />
          <tag k="name" v="Not a node" />
          <tag k="name:en" v="Not a node EN" />
          <tag k="wikipedia" v="sr:Not a node" />
        </way>
      </osm>
    """)
    stats = {}

    self.assertEqual(extract_from_osm(root, "Belgrade", "Serbia", stats=stats), [])
    self.assertEqual(stats, {"skipped_no_wikipedia": 0})

  def test_skips_and_counts_nodes_without_wikipedia(self):
    root = ET.fromstring("""
      <osm>
        <node id="1" lat="44.8" lon="20.5">
          <tag k="name" v="No Wikipedia" />
          <tag k="name:en" v="No Wikipedia EN" />
          <tag k="tourism" v="museum" />
        </node>
        <node id="2" lat="44.8" lon="20.5" />
      </osm>
    """)
    stats = {}

    self.assertEqual(extract_from_osm(root, "Belgrade", "Serbia", stats=stats), [])
    self.assertEqual(stats, {"skipped_no_wikipedia": 2})

  def test_ignores_nodes_without_required_tags(self):
    root = ET.fromstring("""
      <osm>
        <node id="1" lat="44.8" lon="20.5">
          <tag k="wikipedia" v="sr:No tags" />
        </node>
        <node id="2" lat="44.8" lon="20.5">
          <tag k="tourism" v="museum" />
          <tag k="wikipedia" v="sr:No name" />
        </node>
        <node id="3" lat="44.8" lon="20.5">
          <tag k="name" v="No English name" />
          <tag k="wikipedia" v="sr:No English name" />
        </node>
        <node id="4" lat="44.8" lon="20.5">
          <tag k="name:en" v="No local name" />
          <tag k="wikipedia" v="sr:No local name" />
        </node>
        <node id="5" lat="44.8" lon="20.5">
          <tag k="name" v="" />
          <tag k="name:en" v="Empty local name" />
          <tag k="wikipedia" v="sr:Empty local name" />
        </node>
      </osm>
    """)
    stats = {}

    self.assertEqual(extract_from_osm(root, "Belgrade", "Serbia", stats=stats), [])
    self.assertEqual(stats, {"skipped_no_wikipedia": 0})

  def test_ignores_nodes_without_coordinates(self):
    root = ET.fromstring("""
      <osm>
        <node id="1">
          <tag k="name" v="No coordinates" />
          <tag k="name:en" v="No coordinates EN" />
          <tag k="wikipedia" v="sr:No coordinates" />
        </node>
      </osm>
    """)
    stats = {}

    self.assertEqual(extract_from_osm(root, "Belgrade", "Serbia", stats=stats), [])
    self.assertEqual(stats, {"skipped_no_wikipedia": 0})

  def test_parses_wikipedia_tag_on_first_colon(self):
    self.assertEqual(
      parse_wikipedia_tag("sr:Железнички музеј Србије:additional"),
      ("sr", "Железнички музеј Србије:additional"),
    )

  def test_ignores_species_wikidata_tag(self):
    root = ET.fromstring("""
      <osm>
        <node id="1" lat="44.8" lon="20.5">
          <tag k="name" v="Museum" />
          <tag k="name:en" v="Museum EN" />
          <tag k="wikipedia" v="sr:Museum" />
          <tag k="species:wikidata" v="Q999" />
        </node>
      </osm>
    """)

    result = extract_from_osm(root, "Belgrade", "Serbia")

    self.assertEqual([attraction.wikidata for attraction in result], [""])


if __name__ == "__main__":
  unittest.main()
