# Concept

## What it is

Tripwright plans a city trip as a complete day-by-day route between landmarks.

- Input: city, dates, interests (for example history, architecture, parks) and route intensity: relaxed, moderate or intensive. Intensity sets the length of the day, the number of stops and the maximum walking distance per day.
- Output: for each day, landmarks in visiting order with planned times, how to get from each stop to the next (on foot or by public transport, with line and departure time), and a short description of each landmark with a link to its source record. Each day's route can be exported as GPX/KML and PDF for offline use.

## Purpose

A portfolio project showing how an AI pipeline is built from an idea to a usable prototype:

- staged data ingestion and enrichment before anything is stored
- deterministic candidate selection and route optimization
- LLM output checked by code before it is shown
- every description traceable to a source record
- an evaluation set that runs on every prompt or model change

## Data

Open data only.

- OpenStreetMap: landmarks, locations, opening hours, walking paths
- GTFS: public transport stops, lines and timetables
- Open-Meteo: weather forecast
- Wikidata and Wikivoyage: descriptions