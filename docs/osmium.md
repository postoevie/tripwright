# OSM extract and Osmium

Cheat sheet for offline ingest: download a country PBF, clip to a city, filter landmarks.

Data © OpenStreetMap contributors, ODbL 1.0. https://osm.org/copyright

## Install

```bash
brew install osmium-tool   # macOS
```

## Download (Geofabrik)

Serbia (no Belgrade-only extract on Geofabrik — clip after download):

- Page: https://download.geofabrik.de/europe/serbia.html
- PBF: https://download.geofabrik.de/europe/serbia-latest.osm.pbf

```bash
curl -LO https://download.geofabrik.de/europe/serbia-latest.osm.pbf
```

## Clip to city bbox

Format: `minLon,minLat,maxLon,maxLat`.

```bash
# Belgrade (approximate)
osmium extract \
  -b 20.22,44.70,20.65,44.95 \
  serbia-latest.osm.pbf \
  -o belgrade.osm.pbf
```

For a tighter boundary use a polygon file: `osmium extract -p belgrade.poly …`.

## Inspect

```bash
osmium fileinfo belgrade.osm.pbf
osmium cat belgrade.osm.pbf -f opl | head
osmium cat belgrade.osm.pbf -f xml | less
```

## Filter by tags

Object types in expressions: `n` node, `w` way, `r` relation. `nwr` = all.

```bash
# Tourist attractions (nodes, ways, relations)
osmium tags-filter belgrade.osm.pbf \
  nwr/tourism=attraction,museum,viewpoint,gallery \
  -o attractions.osm.pbf

# Historic sites
osmium tags-filter belgrade.osm.pbf \
  nwr/historic \
  -o historic.osm.pbf
```

## Find by name

Search is case-sensitive. Exact value or substring (`*` at start of value).

```bash
# Exact name
osmium tags-filter belgrade.osm.pbf \
  nwr/name="Kalemegdan" \
  -o hit.osm.pbf

# name or name:en
osmium tags-filter belgrade.osm.pbf \
  nwr/name,name:en="Belgrade Fortress" \
  -o hit.osm.pbf

# Substring
osmium tags-filter belgrade.osm.pbf \
  nwr/name=*Kalemegdan \
  -o hit.osm.pbf

osmium cat hit.osm.pbf -f opl | head
```

Omit referenced nodes (smaller output when you only care about the tagged object):

```bash
osmium tags-filter belgrade.osm.pbf -R nwr/name=*Kalemegdan -o hit.osm.pbf
```

## Get by OSM id

```bash
osmium getid belgrade.osm.pbf n123 w456 r789 -o hit.osm.pbf
```

## OSM object types (short)

| Type | Meaning |
|------|---------|
| node | Single point (lat/lon) |
| way | Ordered list of nodes (line or closed area) |
| relation | Group of nodes/ways/relations with roles |

Coordinates for a landmark come from the object geometry (node location, or centroid of a way/relation) — not from a separate geocoder when ingesting from PBF.
