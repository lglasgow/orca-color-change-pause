# Changelog

## 0.1.8 - 2026-12-31

### Changed
- Less stringing at pauses on Bambu printers. With a prime tower, the pause now comes after Orca has retracted the filament and lifted the nozzle, instead of right where the last line ended.
- At a change between the left and right nozzles, the plugin retracts 1 mm before the pause and pushes it back after you press Resume.

## 0.1.7 - 2026-12-27

### Fixed
- On dual-nozzle Bambu printers, the preview showed a whole layer in dark gray when a pause was on at a change between the left and right nozzles. The pause now comes after the old nozzle's last strip on the prime tower. It is still before that nozzle cools down and before the new color loads.

## 0.1.6 - 2026-12-25

### Fixed
- On Bambu printers, the preview could show filament 1 in another filament's color. The label the plugin wrote at each color change began with one of Orca's own tags. Only the preview was wrong: the filament changes and print moves in the sliced file were not affected.

## 0.1.5 - 2026-12-24

### Changed
- Simpler button row: **First layer**, **All**, **None** and **More**. The per-filament buttons, **First use of each color** and **New slices start with** are now under **More**.
- The per-filament buttons now read **Every time [filament] loads** instead of **Before [filament]**.

### Added
- The button that matches your current picks is highlighted.

## 0.1.4 - 2026-12-24

### Security
- The temporary file used while adding pauses is never written through an existing link.
- Carriage returns in a profile's Pause G-code can no longer let a command run while its pause is off.
- Only plain hex filament colors are passed to the panel.

## 0.1.3 - 2026-12-23

### Changed
- The timeline keeps every dot at least 30 pixels apart, so color changes that happen close together no longer overlap. The bar is no longer to scale; the rows still show when each change happens.
- Dots have a larger click area.
- The timeline scrolls sideways when a print has more color changes than fit.

### Added
- Layer labels (L1, L2, ...) under the first color change on each layer.

## 0.1.2 - 2026-12-23

### Added
- **First layer** button, which pauses only at the color changes on layer 1.
- **first layer only** choice under **New slices start with**.

## 0.1.1 - 2026-12-23

### Changed
- The panel reopens after every slice that has color changes. Before, once you closed it, later slices only showed a notification.

## 0.1.0 - 2026-12-23

First version.

- Finds every color change when you slice and lists them in a panel docked under the preview.
- Pause before any color change from the timeline or the list, without slicing again.
- Pause every time a chosen filament loads, at the first use of each color, or at every change.
- Choose which pauses new slices start with.
- Uses the printer profile's own Pause G-code.
