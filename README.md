# WebP → JPG Batch Converter

A desktop app for converting WebP images to JPG in bulk. Drag and drop files or folders, pick where the results go, and control how they're named. It comes in light, dark and Star Trek–style LCARS themes.

## Features

- **Flexible input:** drag and drop files or whole folders, or use **Add Files…** / **Add Folder…**. Folders can be scanned with or without subfolders. Non-WebP files are ignored and duplicates are skipped.
- **Output folder:** choose any folder (it's created if it doesn't exist), or save each JPG next to its original.
- **Naming:** keep the original filenames, or use a custom pattern (see below) with a live preview.
- **JPG options:** quality slider (1–100), background colour for transparent areas, and what to do when a file already exists.
- **Responsive:** conversion runs in the background with a progress bar and a Cancel button.
- **Three themes:** light, dark and LCARS, switchable at any time. Your choice is remembered.

## Requirements

- Python 3.9 or newer
- [Pillow](https://pypi.org/project/pillow/)
- [tkinterdnd2](https://pypi.org/project/tkinterdnd2/) (optional, enables drag and drop)
- tkinter, which ships with Python on Windows and macOS. On Debian/Ubuntu: `sudo apt install python3-tk`

## Installation and usage

```bash
pip install pillow tkinterdnd2
python webp_to_jpg.py
```

Without `tkinterdnd2` the app still works, but you can only add images with the buttons.

## How to use it

1. **Add images.** Drop WebP files or folders onto the list, or use the Add buttons. Select rows and press **Delete** (or **Remove Selected**) to remove them, or use **Clear All**.
2. **Choose an output folder.** Click **Browse…**, or tick *Save next to each original file*.
3. **Set the naming** (optional).
4. **Adjust the JPG settings** (optional).
5. Click **Convert**. Each row shows its status (Queued, Working, Done, Failed or Skipped), and the output folder opens when finished if that option is ticked.

### Naming

| Mode | Result |
|---|---|
| Keep original names | `photo.webp` → `photo.jpg` |
| Custom pattern | Built from the pattern you type |

Custom patterns support two placeholders:

- `{name}`: the original filename (without extension)
- `{n}`: a counter, with a configurable start number and digit count

| Pattern | Start / digits | `photo.webp` becomes |
|---|---|---|
| `{name}_web` | – | `photo_web.jpg` |
| `holiday_{n}` | 1 / 3 | `holiday_001.jpg`, `holiday_002.jpg`, … |
| `{n}-{name}` | 10 / 2 | `10-photo.jpg`, `11-other.jpg`, … |

Characters that aren't allowed in filenames are replaced with `_`.

### If a file already exists

- **Auto-rename:** adds `_1`, `_2`, … to the new file's name (the default)
- **Overwrite:** replaces the existing file. Files created earlier in the same run are never overwritten.
- **Skip:** leaves the existing file alone

### Themes

Use the switches in the top-right corner:

- **Dark mode** toggles between light and dark.
- **LCARS** switches to the LCARS look, with a coloured frame, pill buttons and capitalised labels. It overrides the light/dark setting while it's on.

Your selection is saved to `~/.webp_to_jpg_config.json`.

For the most authentic LCARS look, install the free **Antonio** font. The app uses it automatically if it's installed, and otherwise falls back to the narrowest suitable font on your system.

## Conversion details

- **Transparency:** JPG has no transparency, so transparent areas are filled with the background colour you pick (white by default).
- **Animated WebP:** only the first frame is converted.
- **Orientation:** EXIF rotation is applied so images come out the right way up.
- **Colour profile:** an embedded ICC profile is preserved.
- **Metadata:** other EXIF data is not carried over.

## Troubleshooting

| Problem | Fix |
|---|---|
| Window says drag and drop is unavailable | `pip install tkinterdnd2` |
| `No module named 'tkinter'` (Linux) | `sudo apt install python3-tk` |
| A file shows "Failed" | The file may be corrupt or not a valid WebP. Error details are printed to the terminal. |
| LCARS text isn't in a condensed font | Install the Antonio font and restart the app |

## Files

- `webp_to_jpg.py`: the whole application
- `~/.webp_to_jpg_config.json`: saved theme preference (created automatically)
