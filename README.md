<div align="center">

# L A P S E

**A timelapse workbench for [LightCraft](https://github.com/storytold/lightcraft).**<br>
Grade a few keyframes. Lapse does the other thousand frames.

English | [中文](README.zh.md)

![Windows 64-bit](https://img.shields.io/badge/Windows-64--bit-3776ab)
![LightCraft 0.23.0](https://img.shields.io/badge/LightCraft-0.23.0-41cd52)
![Sony ARW](https://img.shields.io/badge/raw-Sony%20ARW-f58220)
![Status](https://img.shields.io/badge/status-test%20version-f5a623)

<img src="ui/previews/01-work.jpg" alt="The Lapse window: folders, per-frame log, monitor, seven step keys and the brightness curves" width="100%">

<sub>Design picture of the window. Screenshots will follow.</sub>

</div>

## What Lapse is

Lapse is a Windows program for photographers who shoot timelapses in RAW and edit in LightCraft.

You choose a photo folder and grade a few keyframes in LightCraft. Lapse measures the brightness of every photo, carries your grade from one keyframe to the next, evens out jumps in exposure, removes the flicker that is left, and writes an MP4 film.

Your photos and XMP files are not changed. Everything Lapse makes is kept in a hidden folder named `.lapse` inside the photo folder.

## What is tested

| | Tested | Not tested |
| --- | --- | --- |
| Camera | Sony A7R V and A7 V | Other Sony cameras. Lapse reads only ARW files, so other brands do not work |
| Shooting | Aperture priority and shutter priority | Day to night or night to day; exposure changed by hand while shooting |
| System | Windows 11, 64-bit | |
| LightCraft | 0.23.0 | Other versions |

Fix the white balance in the camera before you shoot. If it changes in the middle of a sequence, the colour of the film may jump there. Lapse tells you at which frames.

## Install

1. **LightCraft 0.23.0.** Download `lightcraft-0.23.0-windows-x64.msi` from [its release page](https://github.com/storytold/lightcraft/releases/tag/v0.23.0) and install it. If you already use an older LightCraft: 0.23.0 upgrades your library, and older versions can no longer open it.
2. **Start LightCraft once.** It asks whether to download lens profiles. Lens correction needs them. Decide before your first film: if they are added later, the picture changes.
3. **Lapse.** Download `Lapse-<version>-setup.exe` (for example `Lapse-0.1.0-setup.exe`) from the [Releases page](../../releases) and run it. It needs no administrator rights and brings everything else it uses, including ffmpeg.
4. **The Windows warning.** The installer is not signed, so Windows may say "Windows protected your PC" and name an unknown publisher. Click **More info**, then **Run anyway**.

Lapse is then in the Start menu. To update, close Lapse and run the newer installer; your settings and projects stay.

The whole Lapse window fits on a 1920 × 1080 screen at a Windows display scale of up to 125%. At 150% you scroll a little.

## First start

<!-- Screenshot: the "First start" page with "Found LightCraft 0.23.0" and the orange "Use this LightCraft" key.
![The first start page](docs/images/en/01-first-start.png)
-->

Lapse opens a page named **First start**.

1. **Photo folder**: press **Choose folder…** and choose the folder that holds your timelapse folders. Without a choice, Lapse uses your Pictures folder.
2. **Language**: English, Chinese, or the language of Windows. A change takes effect at the next start.
3. **LightCraft**: when it says "Found LightCraft 0.23.0", press **Use this LightCraft**. The page closes. If LightCraft was not found, press **Search again** after installing it, or **Choose file…** and choose `lightcraft.exe`.

The same page is always available under **Settings** at the top right.

## Quick start: from a photo folder to a film

Put the photos of one sequence in one folder on a disk, for example `Sunset`. A memory card that cannot be written to can only be browsed.

The section PROGRAM has seven step keys and, after them, one execute key. **Click a step key to select the step, then press the execute key to run it.** The text on the execute key says what it will do; orange means it is the next thing to do. When a step is done, its lamp turns green and you click the next step key yourself. Everything is saved as you go. To continue another day, click the folder again.

### 1. Open Folder

<!-- Screenshot: the window before a folder is loaded; the folder list on the left with the photo counts.
![Choosing a photo folder](docs/images/en/02-choose-folder.png)
-->

Under FOLDERS on the left, click a folder that has a number. The number is how many ARW files it holds. Lapse starts metering by itself: it reads the exposure and the brightness of every photo.

<!-- Screenshot: step 1 done, stray frames marked in the curve, "Use suggested range" on the execute key and "Keep all" beside it.
![Choosing the clip range](docs/images/en/03-range.png)
-->

If Lapse finds gaps or stray frames, such as test shots at the start, it suggests a clip range. Press **Use suggested range** to accept it, or **Keep all** for every frame. To set your own range, go to a frame and press <kbd>I</kbd> for the first or <kbd>O</kbd> for the last frame of the film.

### 2. Keyframes

<!-- Screenshot: step 2, the keyframe marks above the brightness curves.
![Keyframes](docs/images/en/04-keyframes.png)
-->

Keyframes are the frames you will grade. Press **Use suggested keys**: Lapse marks the first and the last frame, and more where the light changes much. To add or remove one yourself, go to the frame and press <kbd>1</kbd> or <kbd>0</kbd>. <kbd>←</kbd> and <kbd>→</kbd> move by one frame.

### 3. LightCraft Edit

<!-- Screenshot: LightCraft with only the keyframes, each with 4 stars.
![The keyframes in LightCraft](docs/images/en/05-lightcraft.png)
-->

Press **Open in LightCraft**. LightCraft opens with only your keyframes, in a library of its own. Your usual library is not used, and edits you made there earlier do not appear here.

Grade every keyframe. You do not need to save or export. **Then close LightCraft.** Lapse waits until it is closed.

- Slider values change gradually from one keyframe to the next.
- Masks and the point curve do not: they jump at the next keyframe. If you use them, make them the same on every keyframe.

### 4. Read Back

<!-- Screenshot: step 4 done, a graded keyframe in the monitor.
![After reading back the grades](docs/images/en/06-read-back.png)
-->

Press **Run Step 4**. Lapse reads your grades, works out the settings of every frame between them, and evens out jumps in exposure. The monitor then shows the graded keyframes.

### 5. Visual Preview

<!-- Screenshot: step 5 done, the "Rendered" curve in the scope.
![The visual preview](docs/images/en/07-preview.png)
-->

Press **Run Step 5**. LightCraft renders a small picture of every frame. When it is done, press <kbd>Space</kbd> to play the sequence and look at the light and the colour.

Not right yet? Select step 3 again, press **Edit again**, change the keyframes, close LightCraft, and run steps 4 and 5 again.

### 6. Visual Deflicker

<!-- Screenshot: step 6 done, the monitor on "Deflickered".
![After deflickering](docs/images/en/08-deflicker.png)
-->

If the key says **Not needed**, go on to step 7. If it says **Suggested**, some frames still flicker: press **Run Step 6**, then choose **Deflickered** above the monitor and play it.

The result is only used in the film if you press **Apply** in the export window, in the next step.

### 7. Export

<!-- Screenshot: the export window with all settings and "Apply" pressed.
![The export window](docs/images/en/09-export.png)
-->

Press **Open Export…** and choose:

- **Resolution**: 1080p or 4K.
- **Aspect ratio**: 16:9, 9:16, 1:1 or Original. With **Crop position** you drag the frame to choose which part stays.
- **Frame rate**: 24, 25 or 30. At 30, 300 photos make a film of 10 seconds.
- **Quality**: further right is better, with a larger file.
- **Engine**: leave it on LightCraft. The fallback render makes a film without your grades.
- **Deflicker**: press **Apply** if you ran step 6.
- **Output file**: **Choose location…** changes where the film goes. It cannot go into the photo folder.

Press **Export**. The film is an H.264 MP4 (8-bit, BT.709). When you have checked it, **Clean frames** deletes the rendered frames and frees the space.

If you change something in an earlier step later on, the steps after it say **Stale**. Run them again, or use the key in the export window that reruns them and then exports.

## Questions

### Why do I need LightCraft?

Lapse has no grading tools of its own. You grade in LightCraft, and LightCraft renders every frame, so the film looks the way you graded it. Without LightCraft you can still open a folder, let Lapse meter it, and look at the photos.

### Are my photos changed?

No. Lapse writes only into the hidden `.lapse` folder. The ARW and XMP files stay as they are, and nothing is uploaded. If you delete `.lapse`, Lapse starts again from nothing and the grades of your keyframes are lost.

### Does Lapse use the internet?

Once, when the window starts: it asks GitHub for the number of the newest version and tells you if yours is older. It sends nothing about you or your photos; GitHub sees your IP address, as with any web page. It downloads nothing. You can switch this off under **Settings**, **Updates**. Everything else works without a connection.

### How much disk space does it take?

For the export, count for each frame about 2 MB at 1080p and 8 MB at 4K: a film of 1,000 frames needs about 2 GB or 8 GB free on the drive with the photos. Count double if deflicker is applied. A 9:16 film from landscape photos needs about 5 MB or 19 MB a frame. Lapse checks this first and does not start if there is too little. The files are usually smaller than this.

The `.lapse` folder also keeps small pictures for the monitor.

### How long does it take?

There is one measurement so far: 298 frames to a 1080p film took about 16 minutes on one PC, about 3.3 seconds per frame. Your PC may be faster or slower.

### Can I stop in the middle?

Yes. Press **Stop metering**, **Cancel** or **Cancel export**, or close the window. Finished frames are kept, and the next run goes on from there. While LightCraft is open in step 3, do not press **Cancel**: it closes LightCraft.

### Something failed. What now?

<!-- Screenshot: a failure notice in the monitor with the "Export Diagnostics" key.
![Saving the diagnostics package](docs/images/en/10-diagnostics.png)
-->

1. Read the amber notice. It says what went wrong. Most steps can simply be run again; what was finished is kept.
2. If a LightCraft step failed, make sure LightCraft is closed, then try again.
3. If it fails again, press **Export Diagnostics** in the notice, or in **Settings**. Lapse shows the files it will pack. Press **Save…** and choose a place.
4. Open an [issue](../../issues), say what you did, and attach the zip file. Issues are public.

The package holds logs and version numbers. It holds no photos and no GPS positions, and your user name is removed. The names of photo folders and photo files stay in it. Lapse uploads nothing; you decide who gets the file.

### A folder says "Browse only"

Lapse cannot write there, or another Lapse window or command is using the folder. Copy the photos to a disk, or close the other one.

### How do I remove Lapse?

Uninstall it in the Windows settings. Your photos, the `.lapse` folders and your settings (`.lapse` in your user folder) stay; delete them yourself if you no longer need them.

## Command line and AI assistants

Lapse also runs without a window, from a script or from an AI assistant through MCP: [docs/command-line.md](docs/command-line.md) (English). It also says how to run Lapse from the source code.

## Licence

Lapse is under the [MIT licence](LICENSE). The parts it uses have their own licences: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). LightCraft is a separate program with its own licence.
