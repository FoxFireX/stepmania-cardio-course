import math
import os
import random
import re
from html import unescape
from pathlib import Path

# --- CONFIGURATION ---
SONGS_DIR = Path("\\\\nas\\media\\Stepmania\\Songs")
OUTPUT_DIR = Path("\\\\nas\\media\\Stepmania\\Courses\\Cardio Workout")
FAVORITES_STATS_PATH = Path(r"\\desktop-le2gt63\C\Games\OutFox 0.5.0 Alpha Win64\Save\LocalProfiles\00000000\Stats.xml")
FAVORITE_WEIGHT = 2  # Set to 1 to disable favorite weighting.
MAX_FAVORITE_WEIGHT = 100
TARGET_MIN_NPS = 2.2
TARGET_MAX_NPS = 3.3
MAX_JUMP_PERCENTAGE = 0.07
MAX_MINE_PERCENTAGE = 0.10  # Restrict charts that use mines as artificial density
MIN_SONG_DURATION = 80 
MAX_SONG_DURATION = 360  # Hard limit: Reject any individual song longer than 6 minutes

# --- AUDIT ENGINE ---
# Add substrings of titles you want to track to debug why they are failing/passing
AUDIT_LIST = ["POP STARS", "Go Getters", "DO U", "Rebellion"]
audit_report = []

PROFILE_SETTINGS = {
    "standard": {
        "min_nps": TARGET_MIN_NPS,
        "max_nps": TARGET_MAX_NPS,
        "max_jumps": MAX_JUMP_PERCENTAGE,
        "max_mines": MAX_MINE_PERCENTAGE,
        "min_song_duration": MIN_SONG_DURATION,
        "max_song_duration": MAX_SONG_DURATION,
    },
    "lower-intensity": {
        "min_nps": TARGET_MIN_NPS * 0.9,
        "max_nps": TARGET_MAX_NPS * 0.9,
        "max_jumps": MAX_JUMP_PERCENTAGE,
        "max_mines": MAX_MINE_PERCENTAGE,
        "min_song_duration": MIN_SONG_DURATION,
        "max_song_duration": MAX_SONG_DURATION,
    },
}

def load_favorite_songs(stats_path):
    """Extract OutFox favorite group/song keys from a profile Stats.xml file."""
    content = Path(stats_path).read_text(encoding="utf-8")

    # Read only FavSongs because its numbered child tags are not valid XML names.
    section = re.search(r'<FavSongs\b[^>]*>(.*?)</FavSongs\s*>', content, re.DOTALL | re.IGNORECASE)
    if section is None:
        raise ValueError(f"No <FavSongs> section found in {stats_path}")

    entries = re.findall(r'<(\d+)>(.*?)</\1\s*>', section.group(1), re.DOTALL)
    if section.group(1).strip() and not entries:
        raise ValueError(f"No numbered favorite entries found in {stats_path}")

    favorite_songs = set()
    for _, value in entries:
        song_path = unescape(value.strip()).replace("\\", "/")
        path_parts = [part for part in song_path.split("/") if part]
        if len(path_parts) < 2:
            raise ValueError(f"Invalid favorite song path in {stats_path}: {song_path!r}")
        favorite_songs.add((path_parts[-2].casefold(), path_parts[-1].casefold()))
    return favorite_songs

def prompt_run_settings():
    """Collect and validate the intensity profile, course length, and course limit."""
    profile_names = list(PROFILE_SETTINGS)
    print("Select an intensity profile:")
    for index, name in enumerate(profile_names, start=1):
        profile = PROFILE_SETTINGS[name]
        print(f"{index}) {name} ({profile['min_nps']:.2f}-{profile['max_nps']:.2f} NPS)")
    print(f"{len(profile_names) + 1}) Custom NPS range")

    # Keep profile selection bounded to the configured choices.
    while True:
        try:
            profile_choice = int(input("Profile number [1]: ") or "1")
            if 1 <= profile_choice <= len(profile_names) + 1:
                break
        except ValueError:
            pass
        print("Choose one of the listed profile numbers.")

    # Validate custom intensity bounds before they reach chart filtering.
    if profile_choice == len(profile_names) + 1:
        settings = dict(PROFILE_SETTINGS["standard"])
        while True:
            try:
                min_nps = float(input("Minimum NPS: "))
                max_nps = float(input("Maximum NPS: "))
                if math.isfinite(min_nps) and math.isfinite(max_nps) and 0 < min_nps < max_nps:
                    settings["min_nps"] = min_nps
                    settings["max_nps"] = max_nps
                    break
            except ValueError:
                pass
            print("Enter finite NPS values where the minimum is positive and below the maximum.")
        profile_name = "custom"
    else:
        profile_name = profile_names[profile_choice - 1]
        settings = dict(PROFILE_SETTINGS[profile_name])

    # Keep the requested course length finite and positive.
    while True:
        try:
            workout_mins = float(input("Target course duration in minutes [45]: ") or "45")
            if math.isfinite(workout_mins) and workout_mins > 0:
                break
        except ValueError:
            pass
        print("Enter a positive finite duration.")

    # Treat a blank course limit as unlimited; reject non-positive limits.
    while True:
        max_courses_input = input("Maximum courses to generate (blank for unlimited): ").strip()
        if not max_courses_input:
            max_courses = None
            break
        try:
            max_courses = int(max_courses_input)
            if max_courses > 0:
                break
        except ValueError:
            pass
        print("Enter a positive whole number, or leave blank for unlimited.")

    while True:
        try:
            favorite_weight = int(input(f"Favorite song weight [{FAVORITE_WEIGHT}]: ") or str(FAVORITE_WEIGHT))
            if 1 <= favorite_weight <= MAX_FAVORITE_WEIGHT:
                break
        except ValueError:
            pass
        print(f"Enter a whole number between 1 and {MAX_FAVORITE_WEIGHT}.")

    settings["profile_name"] = profile_name
    settings["target_set_duration"] = workout_mins * 60
    settings["max_courses"] = max_courses
    settings["favorite_weight"] = favorite_weight
    return settings

def parse_msd(file_path):
    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
        content = f.read()
    content = re.sub(r'//.*', '', content)
    # Use non-greedy matching to prevent metadata fields from absorbing chart bodies
    return re.findall(r'#([^:]+):(.*?);', content, re.DOTALL)

def robust_ssc_parser(file_path: str):
    charts = {}
    current_chart = {}
    inside_note_block = False
    note_buffer = []

    # Regex to clean up inline comments and hidden unicode characters
    clean_pattern = re.compile(r'[\xa0\s]*//.*$')

    # Fast-reject native .sm structures so they step down to the legacy regex engine
    if Path(file_path).suffix.lower() == '.sm':
        return {}
    # ----------------------

    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
        for line in f:
            cleaned = clean_pattern.sub('', line).strip()
            if not cleaned:
                continue

            # 1. Initialize empty dictionary at the true boundary tag
            if cleaned == '#NOTEDATA:;':
                current_chart = {'metadata': {}}
                continue

            if cleaned == '#CHARTNAME:;':
                continue

            if inside_note_block:
                if cleaned == ';':
                    inside_note_block = False
                    current_chart['notes'] = "".join(note_buffer)
                    # 2. Extract key when saving, handle files that lack explicit values Safely
                    diff_key = current_chart.get('difficulty', 'Unknown')
                    charts[diff_key] = current_chart
                    note_buffer = []
                else:
                    note_buffer.append(cleaned + '\n')
                continue

            if cleaned.startswith('#') and ':' in cleaned:
                tag_content = cleaned[1:].rstrip(';')
                tag_name, _, tag_value = tag_content.partition(':')
                
                tag_name = tag_name.upper()
                if tag_name == 'NOTES':
                    inside_note_block = True
                elif tag_name == 'DIFFICULTY':
                    current_chart['difficulty'] = tag_value
                elif current_chart and tag_name in ['METER', 'STEPSTYPE', 'CREDIT', 'CHARTNAME']:
                    current_chart['metadata'][tag_name] = tag_value

    return charts

def calculate_duration(bpm_string, stops_string, total_measures):
    if not bpm_string: return 0
    bpms = []
    for pair in bpm_string.split(','):
        if '=' in pair:
            b, b_val = pair.split('=')
            bpms.append((float(b), float(b_val)))
    stops = []
    if stops_string:
        for pair in stops_string.split(','):
            if '=' in pair:
                b, s_val = pair.split('=')
                stops.append((float(b), float(s_val)))
                
    total_beats = total_measures * 4
    duration = 0.0
    current_beat = 0.0
    current_bpm = bpms[0][1] if bpms else 120
    bpm_index = 1
    
    while current_beat < total_beats:
        next_change_beat = total_beats
        if bpm_index < len(bpms):
            next_change_beat = bpms[bpm_index][0]
        target_beat = min(next_change_beat, total_beats)
        beat_delta = target_beat - current_beat
        if current_bpm > 0:
            duration += (beat_delta * 60.0) / current_bpm
        current_beat = target_beat
        if next_change_beat == target_beat and bpm_index < len(bpms):
            current_bpm = bpms[bpm_index][1]
            bpm_index += 1
    for stop_beat, stop_time in stops:
        if stop_beat < total_beats:
            duration += stop_time
    return duration

def analyze_chart_advanced(chart_data, duration_est, max_nps=TARGET_MAX_NPS):
    measures = chart_data.split(',')
    total_notes = 0
    jumps = 0
    mines = 0
    measure_note_counts = []
    
    for measure in measures:
        lines = [line.strip() for line in measure.split('\n') if line.strip()]
        measure_notes = 0
        for line in lines:
            if line.isdigit() or 'M' in line:
                step_count = line.count('1') + line.count('2') + line.count('4')
                mines += line.count('M')
                if step_count > 0:
                    measure_notes += 1
                if step_count > 1:
                    jumps += 1
        total_notes += measure_notes
        measure_note_counts.append(measure_notes)
                    
    if total_notes == 0:
        return 0, 0, 0, False
        
    jump_ratio = jumps / total_notes
    mine_ratio = mines / total_notes
    
    total_measures = len(measures)
    if total_measures == 0: return 0, 0, 0, False
    
    seconds_per_measure = duration_est / total_measures
    measures_in_10s = max(1, int(10 / seconds_per_measure))
    
    for i in range(0, len(measure_note_counts), measures_in_10s):
        window_notes = sum(measure_note_counts[i:i+measures_in_10s])
        window_duration = min(10, (len(measure_note_counts[i:i+measures_in_10s]) * seconds_per_measure))
        if window_duration > 0:
            window_nps = window_notes / window_duration
            if window_nps > (max_nps * 1.25):
                return total_notes, jump_ratio, mine_ratio, False
                
    return total_notes, jump_ratio, mine_ratio, True

def build_weighted_pool(matching_pool, favorite_songs, favorite_weight):
    """Create song-level weighted draws, choosing among eligible charts per song."""
    if not 1 <= favorite_weight <= MAX_FAVORITE_WEIGHT:
        raise ValueError(f"Favorite weight must be between 1 and {MAX_FAVORITE_WEIGHT}.")

    songs = {}
    for item in matching_pool:
        song_key = (item['group'].casefold(), item['folder_name'].casefold())
        songs.setdefault(song_key, []).append(item)

    # Weight songs rather than individual charts so chart count does not skew favorites.
    weighted_pool = []
    for song_key, chart_options in songs.items():
        draw_count = favorite_weight if song_key in favorite_songs else 1
        weighted_pool.extend(random.choice(chart_options) for _ in range(draw_count))
    random.shuffle(weighted_pool)
    return weighted_pool

def build_course_sets(filtered_pool, target_set_duration, max_courses):
    """Pack weighted song draws into sets without repeating a song in one set."""
    course_sets = []
    remaining = list(filtered_pool)

    while remaining:
        current_entries = []
        current_duration = 0
        current_songs = set()
        deferred = []
        next_set = []

        for index, item in enumerate(remaining):
            song_key = (item['group'].casefold(), item['folder_name'].casefold())
            if song_key in current_songs:
                # Preserve extra favorite draws for a later course instead of duplicating here.
                deferred.append(item)
                continue
            if current_entries and current_duration + item['duration'] > target_set_duration:
                next_set = remaining[index:]
                break
            current_entries.append(item)
            current_songs.add(song_key)
            current_duration += item['duration']

        if current_entries:
            course_sets.append((current_entries, current_duration))
            if max_courses is not None and len(course_sets) >= max_courses:
                return course_sets
        remaining = deferred + next_set

    return course_sets

def main():
    settings = prompt_run_settings()
    print(f"Using profile: {settings['profile_name']}")
    favorite_songs = load_favorite_songs(FAVORITES_STATS_PATH)
    print(f"Loaded {len(favorite_songs)} favorite songs.")

    print("Locating stepchart files...")
    all_files = list(SONGS_DIR.glob('**/*.sm')) + list(SONGS_DIR.glob('**/*.ssc'))
    ssc_directories = {f.parent for f in all_files if f.suffix == '.ssc'}
    
    filtered_files = []
    for f in all_files:
        # Reject files in hidden AppleDouble resource directories or macOS shadow files
        if ".AppleDouble" in f.parts or f.name.startswith("._"):
            continue
        if f.suffix == '.sm' and f.parent in ssc_directories:
            continue
        filtered_files.append(f)
        
    total_files = len(filtered_files)
    matching_pool = []
    added_charts = set()

    print(f"Analyzing {total_files} files...")
    for index, sm_file in enumerate(filtered_files, start=1):
        percent = (index / total_files) * 100
        bar = '#' * int(percent // 2) + '-' * (50 - int(percent // 2))
        print(f"\r[{bar}] {percent:.1f}% ({index}/{total_files})", end='', flush=True)
        
        try:
            tags = parse_msd(sm_file)
            metadata = {k.strip().upper(): v.strip() for k, v in tags}
            
            title = metadata.get('TITLE', sm_file.parent.name)
            group_name = sm_file.parent.parent.name
            song_folder_name = sm_file.parent.name
            
            bpm_str = metadata.get('BPMS', '')
            stops_str = metadata.get('STOPS', '')
            
            is_audited = any(a_title.lower() in title.lower() for a_title in AUDIT_LIST)
            ssc_charts = robust_ssc_parser(str(sm_file))
            
            processed_charts = []
            if ssc_charts:
                for diff_name, chart_obj in ssc_charts.items():
                    processed_charts.append({
                        'style': chart_obj['metadata'].get('STEPSTYPE', '').strip(),
                        'difficulty': diff_name,
                        'data': chart_obj['notes'].strip()
                    })
            else:
                with open(sm_file, 'r', encoding='utf-8', errors='ignore') as f:
                    raw = f.read()
                
                # Strip comments clean line-by-line first to prevent semicolon token bugs
                cleaned_lines = [line.split('//', 1)[0] for line in raw.splitlines()]
                cleaned_raw = '\n'.join(cleaned_lines)
                
                # Case-insensitive block selector matching any spacing variation
                note_blocks = re.findall(r'#NOTES\s*:\s*(.*?);', cleaned_raw, re.DOTALL | re.IGNORECASE)
                
                for block in note_blocks:
                    # Enforce strict 5-cut maxsplit to isolate parameters from trailing data
                    lines = block.split(':', 5)
                    if len(lines) < 6: 
                        continue
                    processed_charts.append({
                        'style': lines[0].strip(),
                        'difficulty': lines[2].strip(),
                        'data': lines[5].strip()
                    })

            if is_audited and not processed_charts:
                audit_report.append(f"REJECTED: '{title}' - No parseable charts resolved.")

            if not processed_charts:
                print(f"\nFAILED TO PARSE: {sm_file.name} (Structure corrupt or unhandled format)")
                continue

            for chart in processed_charts:
                style = chart['style']
                difficulty_name = chart['difficulty']
                chart_data = chart['data']
                
                if style != "dance-single": continue
                    
                notes, jump_ratio, mine_ratio, passes_window_test = analyze_chart_advanced(
                    chart_data,
                    calculate_duration(bpm_str, stops_str, len(chart_data.split(','))),
                    settings["max_nps"],
                )
                duration_est = calculate_duration(bpm_str, stops_str, len(chart_data.split(',')))
                
                if duration_est == 0: continue
                nps = notes / duration_est
                
                fail_reasons = []
                if not (settings["min_nps"] <= nps <= settings["max_nps"]):
                    fail_reasons.append(f"Global NPS out of bounds ({nps:.2f})")
                if jump_ratio > settings["max_jumps"]:
                    fail_reasons.append(f"Jump ratio too high ({jump_ratio*100:.1f}%)")
                if mine_ratio > settings["max_mines"]:
                    fail_reasons.append(f"Mine content too high ({mine_ratio*100:.1f}%)")
                if not passes_window_test:
                    fail_reasons.append("Localized spike detected (failed rolling window check)")
                if duration_est < settings["min_song_duration"]:
                    fail_reasons.append(f"Duration too short ({duration_est:.0f}s)")
                    
                chart_signature = f"{group_name}/{song_folder_name}:{difficulty_name}"
                
                if is_audited:
                    audit_report.append(f"AUDIT '{title}' [{difficulty_name}] -> NPS: {nps:.2f}, Jumps: {jump_ratio*100:.1f}%, Mines: {mine_ratio*100:.1f}%. Status: {'PASSED' if not fail_reasons else 'FAILED because ' + ', '.join(fail_reasons)}")
                
                if not fail_reasons:
                    if chart_signature in added_charts: continue
                    added_charts.add(chart_signature)
                    matching_pool.append({
                        'group': group_name,
                        'folder_name': song_folder_name,
                        'diff': difficulty_name,
                        'duration': duration_est,
                        'nps': nps,
                        'jumps': jump_ratio,
                        'mines': mine_ratio
                    })
        except Exception as e:
            if is_audited:
                audit_report.append(f"ERROR: Caught exception processing '{title}': {str(e)}")
            continue

    print("\n\n--- AUDIT REPORT ENGINE ---")
    for report in set(audit_report):
        print(report)
    print("---------------------------\n")

    filtered_pool = [song for song in matching_pool if song['duration'] <= settings["max_song_duration"]]
    eligible_songs = {
        (song['group'].casefold(), song['folder_name'].casefold())
        for song in filtered_pool
    }
    matched_favorites = favorite_songs & eligible_songs
    unmatched_favorites = favorite_songs - eligible_songs
    print(f"Matched {len(matched_favorites)} favorites to eligible songs.")
    if unmatched_favorites:
        print("Favorites without an eligible chart:")
        for group, song in sorted(unmatched_favorites):
            print(f"  {group}/{song}")
    if not filtered_pool:
        print("No tracks survived filtration.")
        return

    weighted_pool = build_weighted_pool(
        filtered_pool,
        matched_favorites,
        settings["favorite_weight"],
    )
    course_sets = build_course_sets(
        weighted_pool,
        settings["target_set_duration"],
        settings["max_courses"],
    )
    if settings["max_courses"] is not None:
        print(f"Course limit: {settings['max_courses']}")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    
    for set_index, (entries, set_duration) in enumerate(course_sets, start=1):
        is_final_set = set_index == len(course_sets)
        course_file = OUTPUT_DIR / f"Cardio_Workout_Set_{set_index}.crs"
        with open(course_file, 'w', encoding='utf-8') as f:
            short_suffix = " (Short)" if is_final_set else ""
            f.write(f"#COURSE:[Cardio Workout] Set {set_index:02d}{short_suffix};\n")
            f.write("#GROUP:Cardio Workouts;\n")
            f.write("#BACKGROUND:inline;\n")
            f.write("#BANNER:inline;\n\n")
            for entry in entries:
                f.write(f"// METRICS -> NPS: {entry['nps']:.2f} | Jumps: {entry['jumps']*100:.1f}% | Mines: {entry['mines']*100:.1f}% | Len: {entry['duration']:.0f}s\n")
                f.write(f"#SONG:{entry['group']}/{entry['folder_name']}:{entry['diff']};\n")
        label = "Generated final partial set" if is_final_set else "Generated"
        print(f"{label}: {course_file.name} ({set_duration / 60:.1f} mins)")

if __name__ == "__main__":
    main()