## E2E pipeline abstract (activity)

### Build attractions storage

Attractions are preserved in a single file which can be populated in a different ways.
There are two ortogonal ways to mutate storage - adding new locations and filling their metadata columns.
Data integration must follow ETL(Extract -> Transform -> Load) strategy so three stages are presented: Extract, Enrich, Commit.
Also upsert should act in tracsactional way so already prepared data is used to mutate shared storage. Thus, Extract and Enrich operate on staging entity before It's commited into the clean database.

Extract - add attractions' names, locations and other data
- Import from OSM pbfs - script can extract attractions' names/locations from pbf files and put it into the database. Optionally restrict area by a city (manually, before script).
- Use traveltype.app to load names/locations/other metadata
- Tool for manual populating
- Normalize format for all providers 

Enrich - fill missin data
- Use skill `enrich` which will access Wikipedia/Wikivoyage to fill missing columns in the storage
- Need to define scope of updates cuz updating all table can cost a lot

Commit - transaction to mutate the shared db
- Takes staging prepared table from previous step and commits into the shared db
- Automated tools must dedublicate records - use traveltype/osm ids
- Upsert strategy

### Build initerary

```mermaid
flowchart TB
  Input[City, preferences, pace, date] --> Fetch(Fetch attractions) --> Availability(Availability) --> UserConstraints(User constraints) --> Weather(Filter by weather) -->  Prioritize(Prioritize) --> CalculateRoute(Calculate route) --> Build(Build itinerary) --> Output[User friendly itinerary]
```

- Input - City, preferences, pace, date, already visited, other conditions

Filter/map to candidates depending on user input
- Fetch - retreive attractions for a given location from a storage
- Availability - if possible to detect if attraction is available in this day or closed for visiting - use this info to filter such places
- Use Weather API to filter attractions which cant be visited or warn user about the conditions
- Prioritize attractions by importance and topic preference match
- User Constraints - if user defines other constraints like visiting with children / pets / pregnant - take into account for filtering
- Calculate(optimize) route - with priorities, pace, ave visiting time, distance between locations and max tour time, calculate route (resembles Orienteering Problem)
- Build itinerary - make user-friendly tour description
- Print the itinerary followed by links to resources u used

###Notes: 

- perhaps, take weather to prioritization process 
- add already visited filter in 'list lications' stage 

## List attractions

