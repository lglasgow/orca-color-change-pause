<img src="icon.svg" alt="" width="96">

# Color Change Pause for OrcaSlicer

Choose which color changes your printer pauses at, on a timeline docked under the Preview.
Needs OrcaSlicer 2.5 or later with plugin support (developed against 2.5.4).

![The Color Change Pause panel: a timeline of 10 color changes, with a row for each one showing its filaments, layer and time](screenshot.png)

## Set up

1. In OrcaSlicer, open **File > Plugins**, click **Install plugin** and choose `color_change_pause.py`.
2. Tick **Activate**. Orca asks to let the plugin write to its temporary sliced-plates folder. The plugin needs this to switch pauses on and off.
3. In the process settings, open **Others > Slicing Pipeline Plugin**, click **Add plugin**, pick **Color Change Pause**, and save the process preset. Repeat for each process preset you use.

## Use

Slice a multicolor plate and the panel opens under the preview.

- Click a dot on the timeline, or tick a row, to pause just before that color change. The timeline is spaced so every dot is easy to click, so it isn't to scale. The rows show when each change happens.
- **First layer** pauses only at color changes on layer 1, so you can clear stray filament off the bed before the next color goes down. When printing by object, that covers the first object only.
- **All** and **None** set everything at once. The button that matches your current picks is highlighted.
- **More** has the rest:
  - **Every time [filament] loads** pauses before each change to that filament.
  - **First use of each color** pauses the first time each new filament loads.
  - **New slices start with** sets the default for future slices.

You don't need to slice again after changing pauses. If you do, your picks are kept as long as the color changes are on the same layers.

If you close the panel, it comes back the next time you slice a plate with color changes. To reopen it sooner, go to **File > Plugins**, expand Color Change Pause and run **Open pause panel**.

## Good to know

- The pause is your printer profile's own Pause G-code (`M400 U1` on Bambu printers), the same command as Orca's layer-slider pause.
- It comes before the purge and filament swap, so you can change a spool before it loads.
- The panel shows your current picks. Orca's own sliders don't update when you change them.
- Picks aren't saved in the project file. Reopening a project and slicing starts from your default.
- On non-Bambu printers Orca runs plugins at export, so the timeline appears after the first export. Export again to apply your picks.
- Tested on a real Bambu Lab printer from OrcaSlicer 2.5.4 on macOS. Windows, Linux and non-Bambu printers haven't been tested in the real app.

## Tests

    python3 -W ignore -m unittest

## Changes

See the [changelog](CHANGELOG.md).

## License

[MIT](LICENSE)
