# Brand assets — drop your real files here

The app looks for these exact filenames. Each one is **optional**: if a file is
missing the app automatically falls back (initials badge for stations, the
generic SVG illustration for depots), so nothing ever breaks.

| File            | Used for                                                        | Suggested size            |
|-----------------|-----------------------------------------------------------------|---------------------------|
| `go.png`        | Station map pins (Dealer + GO - COCO) — ALREADY PRESENT (from go.logo.jpg) | 128×128 px, square, transparent PNG |
| `aramco.png`    | Station map pins where RO type is **Aramco**                     | 128×128 px, square, transparent PNG |
| `depot.jpg`     | Default depot photo — map pins + depot dashboard header banner    | ~1200×450 px (wide), JPG/PNG/WebP  |

Notes:

- **Square logos work best for pins.** The pin is a small circle, so a tightly
  cropped square version of the logo reads far better than a wide lock-up
  (i.e. crop to the mark, not the mark + wordmark).
- `depot.jpg` is only the **default**. Any depot with its own uploaded image
  (Depot dashboard → *Upload image*) shows that photo instead, on both the map
  pin and the header.
- After adding/replacing a file just refresh the page — the server sends
  `Cache-Control: no-cache`, so you always get the current version.
- Only use brand marks you have the right to use. Aramco and GO marks belong to
  their owners; supply the official files from your brand guidelines rather than
  re-drawn copies.
