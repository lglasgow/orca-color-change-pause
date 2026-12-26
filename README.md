<img src="icon.svg" alt="" width="96">

# Color Change Pause for OrcaSlicer

Ever had a little wisp of blue or black get stuck in a white section and ruin the whole print?

If you want your multicolor prints to come out perfect, this plugin is for you. It pauses your printer right before the color changes you choose, so you can clear away stray filament before the next color goes down.

I've wanted something like this for over two years, and thanks to Orca plugins, it's finally possible. I hope it helps you as much as it's helped me.

![The Color Change Pause panel: a timeline of 10 color changes, with a row for each one showing its filaments, layer and time](screenshot.png)

## How it works

1. Slice your print. Every color change appears on a timeline under the preview.
2. Click the ones you want to pause at, or click **First layer** to pause only at the first-layer changes.
3. Print. When the printer pauses, clear any stray filament and press **Resume**.

You can change your pauses without slicing again. Just set them before you print or export.

## Set up

You need OrcaSlicer 2.5 or later with plugin support.

1. Get the plugin one of these ways, not both:
   - **From Orca Cloud:** subscribe to Color Change Pause on [Orca Cloud](https://cloud.orcaslicer.com/). Then in OrcaSlicer, open **File > Plugins** and click **Refresh**. New versions arrive through Orca Cloud.
   - **From GitHub:** download [`color_change_pause.py`](https://github.com/lglasgow/orca-color-change-pause/releases/latest/download/color_change_pause.py). Then in OrcaSlicer, open **File > Plugins**, click **Install plugin** and choose the file.
2. Tick **Activate** next to Color Change Pause.
3. Click **Yes** when Orca asks about file access. The plugin needs it to turn pauses on and off in your sliced file.
4. **Don't skip this one:** in the process settings, go to **Others > Slicing Pipeline Plugin**, click **Add plugin**, pick **Color Change Pause** and save the preset. Repeat for each process preset you use.

## Choosing pauses

- **Timeline and list:** click a dot or tick a row to pause just before that change. The timeline isn't to scale; the rows show when each change happens.
- **First layer:** pauses only at color changes on layer 1.
- **All** and **None:** turn every pause on or off.
- **More:** pause every time a certain filament loads, pause at the first use of each color, or choose which pauses new slices start with.

If you slice again, your picks are kept as long as the color changes are on the same layers.

Closed the panel? It comes back the next time you slice a print with color changes. To reopen it sooner, go to **File > Plugins**, expand Color Change Pause and run **Open pause panel**.

## Good to know

- The printer pauses before the purge and filament swap, so you can also use it to change a spool.
- It uses your printer profile's own Pause G-code (`M400 U1` on Bambu printers), the same command as Orca's layer slider.
- Orca's own sliders don't show the pauses you add here.
- Your picks aren't saved in the project file. After reopening a project, slice it and choose them again.
- If you print by object, **First layer** covers only the first object.

## Compatibility

Tested with OrcaSlicer 2.5.4 on macOS and a Bambu Lab H2D. It should also work on Windows and Linux, but I haven't tested those yet.

Non-Bambu printers are untested too. On those, the timeline appears after your first export, and you need to export again to apply your picks.

Tried it on something else, or found a bug? [Open an issue](https://github.com/lglasgow/orca-color-change-pause/issues) and let me know how it went.

## Development

The plugin is one file with no dependencies. Run the tests with:

```bash
python3 -W ignore -m unittest
```

See the [changelog](CHANGELOG.md) for what changed in each version.

## License

[MIT](LICENSE)
