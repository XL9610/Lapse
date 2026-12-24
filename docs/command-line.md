# Lapse from the command line

The same seven steps as in the window, for scripts and AI assistants. If you only want to make a film, the [README](../README.md) ([中文](../README.zh.md)) is enough.

- [The program](#the-program)
- [Grade first, then run](#grade-first-then-run)
- [`lapse run`](#lapse-run)
- [`lapse status`](#lapse-status)
- [`lapse mcp`](#lapse-mcp)
- [`lapse diagnostics`, `repair` and `ui`](#lapse-diagnostics-repair-and-ui)
- [`--project`: where the data is kept](#--project-where-the-data-is-kept)
- [Exit codes](#exit-codes)
- [Settings and environment variables](#settings-and-environment-variables)
- [Run from the source code](#run-from-the-source-code)

## The program

The installer puts the command line program next to the window: `lapse-cli.exe`, in `%LOCALAPPDATA%\Programs\Lapse` unless you chose another folder. It is not added to PATH, so give its full path.

Command Prompt:

```
"%LOCALAPPDATA%\Programs\Lapse\lapse-cli.exe" --version
```

PowerShell:

```
& "$env:LOCALAPPDATA\Programs\Lapse\lapse-cli.exe" --version
```

This page writes `lapse` for that program. `lapse --help` and `lapse <command> --help` list all options.

LightCraft has to be chosen once: open the window and press **Use this LightCraft**, or set the two [environment variables](#settings-and-environment-variables).

## Grade first, then run

No command opens LightCraft for you. Without your grades the film gets the camera defaults of LightCraft. So:

1. In the window, do steps 1 to 3: open the folder, choose the keyframes, grade them in LightCraft, close LightCraft.
2. Close the Lapse window. A folder can be used by only one Lapse at a time.
3. Run the rest:

```
lapse run "<photo folder>" -o "<film>.mp4"
```

## `lapse run`

```
lapse run FOOTAGE -o OUTPUT [options]
```

`FOOTAGE` is a folder of ARW files. `-o` is always required, also when the run stops before step 7.

Before anything runs, Lapse checks that the folder has ARW files. When the run includes step 7, it also checks that the folder of `OUTPUT` exists and is not inside the photo folder, that it can find ffmpeg, and that there is enough disk space. If not, it says why and writes nothing. A new project has no clip range yet, so the space is counted for all photos; give `--range` if the film is shorter.

| Step | Name | What it does |
| --- | --- | --- |
| 1 | Open Folder | Meters every photo, finds gaps and stray frames |
| 2 | Keyframes | Keeps the keyframes of the project; without any, takes the suggested ones |
| 3 | Edit in LightCraft | Reads the grades you made in the window |
| 4 | Read Back & Transition | Works out the settings of every frame and evens out the exposure |
| 5 | Visual Preview | Renders small pictures and measures them |
| 6 | Visual Deflicker | Removes the flicker that is left, when needed |
| 7 | Render & Export | Renders the frames and writes the MP4 |

The names are those of the window, but step 3 does not open LightCraft here: it only reads your grades. In the window, step 4 does that too.

### Options

The defaults are those of a new project. A value you give is saved in the project; an option you leave out keeps the saved value.

| Option | Default | Meaning |
| --- | --- | --- |
| `--project PROJECT` | `FOOTAGE/.lapse` | [Where the data is kept](#--project-where-the-data-is-kept) |
| `--range FIRST,LAST` | the suggested range | First and last frame of the film. Frames count from 0 in file order |
| `--level 0-100` | `100` | How strongly jumps in exposure are evened out, in percent (Smoothing in the window). `0` is off |
| `--curve linear\|smooth` | `linear` | How the settings change between keyframes: in straight lines, or in a smooth curve through all keyframes |
| `--mask-transition on\|off` | `off` | With `on`, masks that match in two neighbouring keyframes move between them; the masks that cannot are listed after step 4 and in the summary's `mask_notes` (null when off or when step 4 did not run) |
| `--region X0,Y0,X1,Y1\|none` | `none` | Meter only this part of the picture. The numbers are fractions from 0 to 1, from the left and the top |
| `--remeter` | | Read again the photos whose metering data is missing. Projects made by an older version may need it once, for `--region` or the white balance check |
| `--wb-compensate` | | Compensate changes of the camera white balance in the sequence. Not saved; give it on every run |
| `--no-fixed-look` | | Do not use one fixed camera profile for the whole sequence: every frame is fitted by itself again, as LightCraft does on its own. The picture may flicker or jump in colour. Not saved; step 4 is made again when the setting differs from the last run |
| `--rebuild-look` | | Make the fixed camera profile again, even if one exists |
| `--deflicker auto\|on\|off` | `auto` | `auto` runs step 6 only when frames flicker, and uses the result in the film |
| `--resolution 1080p\|4k` | `1080p` | |
| `--aspect auto\|16:9\|9:16\|1:1\|original` | `auto` | `auto` is 16:9, or 9:16 for upright photos |
| `--crop-position 0-1` | `0.5` | Which part the crop keeps: `0` left or top, `0.5` the centre, `1` right or bottom |
| `--fps 24\|25\|30` | `30` | |
| `--crf 14-28` | `18` | Quality. Smaller is better, with a larger file |
| `--engine lightcraft\|fallback` | `lightcraft` | `fallback` makes a film without LightCraft and without your grades. It skips steps 2 to 6 and has no deflicker |
| `--from 1-7`, `--to 1-7` | `1`, `7` | Run only these steps |
| `--json` | | One JSON object per line instead of text |

An option of a step outside `--from` and `--to` is refused: `--range` belongs to step 1; `--level`, `--curve`, `--mask-transition` and `--region` to step 4; `--deflicker` to steps 6 and 7; `--resolution`, `--aspect`, `--crop-position`, `--fps`, `--crf` and `--engine` to step 7.

`--from` is also refused when an earlier step has not run or is stale, or when the photos in the folder have changed. Run from step 1 then; what is still valid is not made again. After you graded in LightCraft again, `--from 4` and later are refused until step 3 has read the grades back.

Examples:

```
lapse run "<photo folder>" -o "Sunset.mp4" --resolution 4k --fps 25
lapse run "<photo folder>" -o "Sunset.mp4" --to 5
lapse run "<photo folder>" -o "Sunset_vertical.mp4" --from 7 --aspect 9:16 --crop-position 0.3
```

<kbd>Ctrl</kbd>+<kbd>C</kbd> cancels. Frames already rendered are kept for the next run, and no unfinished MP4 is left.

### Output with `--json`

Every line on standard output is one object; `event` says which kind.

| `event` | Fields |
| --- | --- |
| `start` | `step`, `name` |
| `done` | `step`, `name`, `details` |
| `skipped` | `step`, `name`, `reason`, `reason_code` |
| `error` | `step` (or `null`), `code`, `message` |
| `summary` | Last line of a run that succeeded: `clip_range`, `suggested_range`, `frame_count`, `keyframes`, `keyframes_outside`, `keyframes_note`, `level_min`, `level_max`, `deflicker_ran`, `top_before`, `top_after`, `skipped`, `photos_changed`, `photos_changed_code`, `wb_jumps`, `wb_compensation`, `wb_record_ignored`, `output`, `region` (only when set), `elapsed` (seconds) |

`keyframes_outside` are the keyframes outside the clip range. `keyframes_note` is the text that says that a keyframe was left out of the transition because it was never graded, that every graded one is outside the clip range, or that none was graded yet; else `null`.

`code` is one of `step_failed`, `not_run`, `stale_step`, `locked`, `bad_args`, `project_damaged`, `cancelled`. Test `code`, `reason_code` and `state_code`; `name`, `details`, `reason` and `message` are texts in the [language of the program](#language).

## `lapse status`

```
lapse status PATH [--json]
```

Shows the state of each step, the clip range, the keyframes and the last film. `PATH` is a photo folder or a project folder. It changes nothing and also works while another Lapse is using the folder.

With `--json` it prints one object: `steps` (each with `step`, `name`, `state` and `state_code`: `not_run`, `done`, `stale` or `not_needed`), `clip_range`, `keyframes`, `output`, and `region` when one is set. For a damaged project file it prints `{"damaged": true, "items": [...]}` and exits 2.

## `lapse mcp`

```
lapse mcp
```

Starts an MCP server on standard input and output, for an AI assistant. It opens no network port. Your assistant starts it; you add it to the assistant's MCP settings. Many clients use this form:

```json
{
  "mcpServers": {
    "lapse": {
      "command": "<Lapse folder>\\lapse-cli.exe",
      "args": ["mcp"]
    }
  }
}
```

| Tool | What it does |
| --- | --- |
| `status(project)` | What `lapse status --json` gives, plus `running`, `progress` and the `outcome` of the last run |
| `run(footage, output, ...)` | Starts a run in the background and returns at once. Ask `status` for the progress and the result |
| `cancel(project)` | Stops the run; finished frames are kept |
| `scores(project)` | How much each frame flickers, before and after deflickering |
| `frame(project, index, stage)` | A JPEG of one frame, at most 960 pixels on the long side. `stage` is `preview`, `deflickered` or `final` |

`project` is a photo folder or a project folder. `run` also takes `project`, `from_step`, `to_step`, `range` (as `[FIRST, LAST]`), `level`, `deflicker`, `resolution`, `aspect`, `crop_position`, `fps`, `crf`, `engine`, `wb_compensate` and `mask_transition` (`"on"` or `"off"`), with the meaning they have for `lapse run`. It has no `curve`, `region` or `remeter`; set these with `lapse run`, and the project keeps the first two.

One run at a time. Closing the assistant cancels it.

## `lapse diagnostics`, `repair` and `ui`

```
lapse diagnostics FILE.zip
```

Lists the files of the diagnostics package, then saves it: logs and version numbers, no photos, no GPS positions, and your user name removed. Names of photo folders and photo files stay in it. Nothing is uploaded. The file must be new, end in `.zip`, and not be in a photo folder. The logs themselves are in `.lapse\logs` in your user folder.

```
lapse repair FOOTAGE [--project PROJECT]
```

Replaces invalid values in a damaged project file with safe ones and lists what it changed. A file that cannot be read at all, for example after a power cut, becomes a new one with the default settings; the brightness values stay. The old file is kept as `project.damaged.json`.

```
lapse ui [FOLDER]
```

Opens the window, and loads `FOLDER` when one is given. With the installed version, `Lapse.exe` does the same.

## `--project`: where the data is kept

Without `--project`, Lapse keeps its data in `.lapse` inside the photo folder, as the window does.

With `--project` it uses the folder you give and writes nothing into the photo folder, which suits photos on a drive you cannot write to. The folder must be outside the photo folder. Give the same `--project` on every run. The window cannot open such a project; it reads only the `.lapse` inside a photo folder. So its keyframes cannot be graded through Lapse, and the film gets the camera defaults.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | A step failed, or the diagnostics package could not be written |
| 2 | Refused before anything ran: a wrong option, a folder without photos, a film that cannot be written, no ffmpeg, too little disk space, an earlier step missing or stale, the folder in use, a damaged project file |
| 130 | Cancelled |

Output is UTF-8. Error texts go to standard error; with `--json`, errors of `lapse run` are lines on standard output.

## Settings and environment variables

The window, the command line and the MCP server find their programs in the same way. The first one that is set counts:

1. the environment variable;
2. `.env.local` in the repository (source code only; the installed version does not read it);
3. `.lapse\settings.json` in your user folder, written by the **Settings** page;
4. what Lapse finds by itself: ffmpeg, and the Pictures folder. LightCraft that was only found is not used until you confirm it in the window.

| Variable | Key in `settings.json` | Meaning |
| --- | --- | --- |
| `LAPSE_LIGHTCRAFT_CLI` | `lightcraft_cli` | Path of `lightcraft-cli.exe` |
| `LAPSE_LIGHTCRAFT_APP` | `lightcraft_app` | Path of `lightcraft.exe` |
| `LAPSE_FFMPEG` | `ffmpeg` | Path of `ffmpeg.exe`. The installed version brings its own |
| `LAPSE_PHOTOS_DIR` | `photos_dir` | The folder at the top of the folder list in the window |
| `LAPSE_LANG` | `language` | `zh` or `en` |
| | `check_updates` | `false`: the window does not ask GitHub for a newer version at its start. No command uses the network |

### Language

Texts are in Chinese or English: `LAPSE_LANG`, else `language` in the settings, else the language of Windows (Chinese for any Chinese system, English for all others). The help of the options is always in English.

## Run from the source code

You need [uv](https://docs.astral.sh/uv/), LightCraft and ffmpeg. In the repository:

```
uv sync
uv run lapse ui
uv run lapse run "<photo folder>" -o "Sunset.mp4"
```

ffmpeg has to be on PATH, or chosen in **Settings**. To set paths for development, copy `.env.example` to `.env.local`. For an MCP client, use the command `uv` with the arguments `run`, `--directory`, `<repository folder>`, `lapse`, `mcp`.

Before a change:

```
uv run pytest
uv run ruff check
```

Tests that need photos, LightCraft or a display are skipped unless they are set up; see [spec/92-footage.md](../spec/92-footage.md). The requirements are in [spec](../spec) (Chinese), the design of the window in [ui](../ui).

### Build the installer

```
uv run --locked --no-dev --group build python tools/build_installer.py
```

makes `dist/Lapse-<version>-setup.exe` on a Windows machine with nothing but uv ([spec/20-installer.md](../spec/20-installer.md)), and next to it the ffmpeg sources that have to be published together with it.
