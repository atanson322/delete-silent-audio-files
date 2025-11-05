import os
import shutil
import subprocess
import argparse
import time
import sys
from pydub import AudioSegment
from pydub.silence import detect_nonsilent

AUDIO_EXTENSIONS = ('.wav', '.mp3', '.flac', '.ogg', '.m4a')
DEFAULT_DIRECTORY = r'C:\Users\FlowPC\Documents\REAPER Media\SILENT TEST'  # change as needed
TRASH_NAME = 'silent-files-for-deletion'  # fixed destination subfolder name
SILENCE_THRESH = -50  # in dBFS
MIN_NON_SILENT_MS = 1000  # minimum non-silent chunk in ms

def find_ffmpeg_and_ffprobe():
    candidates = [
        os.getenv("FFMPEG_PATH"),
        os.path.join(os.getenv("LOCALAPPDATA", ""), "Programs", "ffmpeg", "bin", "ffmpeg.exe"),
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        r"C:\ffmpeg\bin\ffmpeg.exe",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            ffmpeg = c
            ffprobe = os.path.join(os.path.dirname(c), "ffprobe.exe")
            if os.path.isfile(ffprobe):
                return ffmpeg, ffprobe
            return ffmpeg, None
    # try system PATH
    try:
        p = subprocess.run(["where", "ffmpeg"], capture_output=True, text=True)
        if p.returncode == 0:
            ffmpeg = p.stdout.splitlines()[0].strip()
            ffprobe = os.path.join(os.path.dirname(ffmpeg), "ffprobe.exe")
            if os.path.isfile(ffprobe):
                return ffmpeg, ffprobe
            return ffmpeg, None
    except Exception:
        pass
    return None, None

ffmpeg_path, ffprobe_path = find_ffmpeg_and_ffprobe()
if ffmpeg_path:
    AudioSegment.converter = ffmpeg_path
if ffprobe_path:
    AudioSegment.ffprobe = ffprobe_path

HAS_FFMPEG = bool(ffmpeg_path)
if not HAS_FFMPEG:
    print("Warning: ffmpeg not found. Script will only process .wav files to avoid WinError 2.")
    print("Install ffmpeg or set FFMPEG_PATH to enable processing of compressed formats (mp3/m4a/etc).")

def is_silent(file_path):
    try:
        audio = AudioSegment.from_file(file_path)
        nonsilent = detect_nonsilent(audio, min_silence_len=MIN_NON_SILENT_MS, silence_thresh=SILENCE_THRESH)
        return len(nonsilent) == 0
    except Exception as e:
        return e  # signal error

def human_time(seconds):
    if seconds < 60:
        return f"{seconds:.1f}s"
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m}m{s:02d}s"

def scan_files_recursive(parent_dir, trash_name):
    files = []
    for root, dirs, filenames in os.walk(parent_dir):
        # skip the trash folder if it exists
        dirs[:] = [d for d in dirs if d.lower() != trash_name.lower()]
        for fn in filenames:
            if not fn.lower().endswith(AUDIO_EXTENSIONS):
                continue
            if not HAS_FFMPEG and not fn.lower().endswith('.wav'):
                continue
            full_path = os.path.join(root, fn)
            rel_display = os.path.relpath(full_path, parent_dir)
            files.append((full_path, rel_display))
    return files

def unique_dest_path(dest_dir, base_name):
    name, ext = os.path.splitext(base_name)
    candidate = os.path.join(dest_dir, base_name)
    n = 1
    while os.path.exists(candidate):
        candidate = os.path.join(dest_dir, f"{name} ({n}){ext}")
        n += 1
    return candidate

def delete_silent_files(parent_dir, move_instead=True, dry_run=False, verbose=False):
    trash_dir = os.path.join(parent_dir, TRASH_NAME)
    files = scan_files_recursive(parent_dir, TRASH_NAME)
    total = len(files)
    if total == 0:
        print(f"No audio files to process in {parent_dir}")
        return

    if move_instead:
        os.makedirs(trash_dir, exist_ok=True)

    print(f"Scanning {total} files in: {parent_dir}")
    if move_instead:
        print(f"Silent files will be moved to: {trash_dir}")
    else:
        print("Silent files will be deleted.")
    if dry_run:
        print("DRY RUN mode: no files will be changed.")

    processed = 0
    moved = 0
    deleted = 0
    skipped = 0
    errors = 0
    start_time = time.time()
    avg_time = 0.0

    # progress line length handling
    def print_progress(i, name, status, elapsed, eta):
        line = f"[{i}/{total}] {name} - {status} | Elapsed: {human_time(elapsed)} ETA: {human_time(eta)}"
        # pad/clear line
        terminal_width = shutil.get_terminal_size((80, 20)).columns
        if len(line) < terminal_width:
            line = line.ljust(terminal_width)
        sys.stdout.write("\r" + line)
        sys.stdout.flush()

    for i, (file_path, rel_display) in enumerate(files, start=1):
        t0 = time.time()
        processed += 1

        # show initial progress
        print_progress(i, rel_display, "processing...", time.time() - start_time, 0.0)

        result = is_silent(file_path)
        t1 = time.time()
        elapsed = t1 - start_time
        this_time = t1 - t0
        # update running average for ETA
        avg_time = ((avg_time * (processed - 1)) + this_time) / processed
        eta = avg_time * (total - i)

        if isinstance(result, Exception):
            errors += 1
            status = "error (see verbose)"
            print_progress(i, rel_display, status, elapsed, eta)
            if verbose:
                print()
                print(f" Error reading {rel_display}: {result}")
            continue

        if result:  # silent
            if move_instead:
                base_name = os.path.basename(file_path)  # flatten into trash folder
                dest = unique_dest_path(trash_dir, base_name)
                if dry_run:
                    status = f"would move -> {os.path.relpath(dest, parent_dir)}"
                else:
                    try:
                        shutil.move(file_path, dest)
                        moved += 1
                        status = "moved"
                    except Exception as e:
                        errors += 1
                        status = f"move error: {e}"
            else:
                if dry_run:
                    status = "would delete"
                else:
                    try:
                        os.remove(file_path)
                        deleted += 1
                        status = "deleted"
                    except Exception as e:
                        errors += 1
                        status = f"delete error: {e}"
        else:
            skipped += 1
            status = "kept (not silent)"

        # print final per-file status (updates the progress line)
        print_progress(i, rel_display, status, elapsed, eta)

        # if verbose, print a newline with more info
        if verbose:
            print()
            print(f"  {rel_display}: {status}")

    # finalize progress (move to next line)
    print()
    total_time = time.time() - start_time
    print("\nSummary:")
    print(f"  Scanned:  {total}")
    print(f"  Kept:     {skipped}")
    if move_instead:
        print(f"  Moved:    {moved}")
    else:
        print(f"  Deleted:  {deleted}")
    print(f"  Errors:   {errors}")
    print(f"  Time:     {human_time(total_time)}")
    if total > 0:
        print(f"  Avg/file: {human_time(total_time/total)}")

def prompt_for_directory(default_path):
    print(f'Enter parent directory to scan (press Enter for default: "{default_path}")')
    choice = input("> ").strip().strip('"')
    directory = choice or default_path
    directory = os.path.abspath(os.path.expanduser(directory))
    if not os.path.isdir(directory):
        print(f"Directory not found: {directory}")
        sys.exit(1)
    return directory

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Move (default) or delete silent audio files, scanning subfolders.")
    parser.add_argument("--dir", "-d", help="Parent directory to scan. If omitted, you will be prompted.")
    parser.add_argument("--delete", action="store_true", help="Delete silent files instead of moving")
    parser.add_argument("--dry-run", action="store_true", help="Show actions without changing files")
    parser.add_argument("--verbose", "-v", action="store_true", help="Verbose output")
    args = parser.parse_args()

    target_dir = args.dir or prompt_for_directory(DEFAULT_DIRECTORY)
    move_instead = not args.delete  # default is move to TRASH_NAME

    delete_silent_files(target_dir, move_instead=move_instead, dry_run=args.dry_run, verbose=args.verbose)