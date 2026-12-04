# StepMania Cardio Course Generator

An automated tool to procedurally generate balanced, steady-state fitness playlists (Courses) from your StepMania or Project OutFox song library. It scans your files, filters out charts with high-impact or rhythm-breaking patterns, and bundles them into target-length cardio sets.

## Features

* **Procedural Packing**: Groups songs randomly into cohesive workout blocks targeting a specific session duration (e.g., 45 minutes).
* **Cardio-Focused Filtering**: Eliminates charts that drop below or exceed your physical intensity parameters.
* **Impact Reduction**: Screens out tracks containing excessive double-steps (jumps) to protect joints during prolonged play.
* **Gimmick Removal**: Rejects charts with heavy mine distributions that inflate step-density metrics artificially without maintaining a steady cadence.

## Prerequisites

* **Python 3.10 or higher**
* A local or network-accessible StepMania song repository containing standard `.sm` or `.ssc` files.

## Installation

1. Clone or download this repository to your local machine.
2. Ensure Python is installed by running:

```bash
python --version
```

## Configuration

Open `custom-course.py` in a text editor to adjust file locations or edit the built-in profile presets. Intensity, course duration, and output limits can be selected interactively each time the script runs.

### Path Resolution
Update the network paths to point to your actual installation directory structure:

```python
SONGS_DIR = Path("\\\\nas\\media\\Stepmania\\Songs")
OUTPUT_DIR = Path("\\\\nas\\media\\Stepmania\\Courses\\Cardio Workout")
FAVORITES_STATS_PATH = Path(r"C:\Path\To\OutFox\Save\LocalProfiles\00000000\Stats.xml")
FAVORITE_WEIGHT = 2
```

`FAVORITES_STATS_PATH` should point to the OutFox profile's `Stats.xml`; `FAVORITE_WEIGHT` is the default number of selection draws per favorite song (`1` disables weighting). The run prompt accepts weights from 1 to 100.

## Usage

Run the generation script from your terminal:

```bash
python custom-course.py
```

At startup, choose an intensity profile:

* **standard**: 2.2–3.3 NPS, using the configured defaults.
* **lower-intensity**: 90% of the standard profile bounds (currently about 1.98–2.97 NPS).
* **custom**: Enter your own minimum and maximum NPS; jump, mine, and song-duration limits remain at the standard profile values.

Then enter the target duration for each course (default: 45 minutes), an optional maximum number of course files, and a favorite song weight (default: 2, range 1–100). A weight of 2 gives each favorite song two draws; repeated favorites can appear in later course files, but not twice in one course. Set the weight to 1 to disable the boost. Leave the course limit blank to use all eligible charts, as before. NPS is only a rough intensity proxy and cannot guarantee a particular heart rate; use workout results to tune a profile.

The script scans your database, audits files against the selected settings, reports favorites with no eligible chart, and writes sequential `.crs` files directly to your designated output directory. A course limit applies to files generated in the current run; previously generated files beyond that limit are not removed.

## StepMania / OutFox Integration Constraints

To ensure StepMania reads, groups, and sorts the generated playlists accurately without parsing errors:

1. **Required Directory Nesting**: The output directory must be configured exactly one level deep relative to the root `Courses` directory (e.g., `Courses/Cardio Workout/`). Placing `.crs` files directly in the root folder causes parsing dropouts and broken song metadata lists on several engine variants.
2. **Menu Sorting**: Ensure your selection menu inside the game is set to **Group** or **Title**. Sorting by *Length* or *Difficulty* will override the zero-padded sequential order (`Set 01`, `Set 02`) established by the generation script.
3. **Cache Flushing**: Because this script operates directly on the raw file system, StepMania will not automatically register adjustments made to underlying `.sm`/`.ssc` files. If you modify your song files, clear your game's `Cache/` folder to force a clean database re-index.