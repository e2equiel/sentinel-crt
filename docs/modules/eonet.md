# EONET Globe Module

## Overview

`EONETGlobeModule` (screen `04 EARTH WATCH`) shows active natural events on a wireframe 3D globe when the OpenGL renderer is available. The globe eases to each event in turn (7 s each), with a callout card linked to its marker and the full event feed on the left. Without OpenGL it falls back to the original rotating ASCII globe.

`EONETTracker` merges two feeds, newest first, refreshed hourly:

- NASA EONET: the 20 most recent events (fires, storms, volcanoes, ice...).
- USGS: the 8 most recent M4.5+ earthquakes of the last day, drawn as rings sized by magnitude, with depth on the card.

## Configuration

The module uses shared layout values from `config.CONFIG`, notably `margins`, to anchor the HUD. No module-specific settings are required.

## Data Flow

When the module loads it instantiates `EONETTracker`, immediately fetches the latest events, and schedules hourly updates. Each render pass projects event coordinates onto the globe, draws dashed guidance lines, and tags entries in a HUD list with category-aware colors.

## Display Elements

- Rotating ASCII globe rendered via `ASCIIGlobe`.
- HUD panel listing up to eight recent events with indexed tags, titles, categories, and proximity markers.
- Visual indicators for event locations on the globe, including dashed projections and highlighted markers.
