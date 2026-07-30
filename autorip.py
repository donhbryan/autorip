#!/usr/bin/env python3
import os
import subprocess
import time
from datetime import datetime
import urllib.request
import urllib.error
import pyudev
import libdiscid
import musicbrainzngs
import mutagen.flac
from mutagen.flac import Picture

# --- CONFIGURATION ---
DEVICE = "/dev/sr0"  # Default path for external USB optical drives on Debian
OUTPUT_BASE_DIR = os.path.expanduser("~/Music/Rips")
USER_AGENT_APP = "DebianAutoRipper"
USER_AGENT_VERSION = "1.0"
USER_AGENT_CONTACT = "donhbryan@gmail.com"  # MusicBrainz requests a contact email

# --- NOTIFICATION CONFIGURATION ---
NTFY_TOPIC = "cd_rips-bun-a-fire-pon-babylon-hed"
NTFY_URL = f"https://ntfy.sh/{NTFY_TOPIC}"

# Initialize MusicBrainz API client
musicbrainzngs.set_useragent(USER_AGENT_APP, USER_AGENT_VERSION, USER_AGENT_CONTACT)

def send_notification(title, message, priority="default", tags=None):
    """Send a push notification to your phone via ntfy.sh using standard library tools."""
    try:
        headers = {
            "Title": title.encode("utf-8"),
            "Priority": priority
        }
        if tags:
            headers["Tags"] = tags
            
        req = urllib.request.Request(
            NTFY_URL, 
            data=message.encode("utf-8"), 
            headers=headers, 
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=5) as response:
            pass
    except Exception as e:
        print(f"[Warning] Could not send push notification: {e}")

def is_audio_cd(device_path):
    """Check if the inserted disc contains audio tracks."""
    try:
        disc = libdiscid.read(device_path)
        return disc.last_track >= disc.first_track
    except libdiscid.DiscError:
        return False

def get_musicbrainz_metadata(disc):
    """Query MusicBrainz using the disc's unique TOC (Table of Contents) DiscID."""
    try:
        print(f"Querying MusicBrainz for DiscID: {disc.id}...", flush=True)
        result = musicbrainzngs.get_releases_by_discid(
            disc.id, 
            includes=["artists", "recordings"]
        )
        release = result["disc"]["release-list"][0]
        
        artist = release["artist-credit"][0]["artist"]["name"]
        album = release["title"]
        date = release.get("date", "Unknown Year")
        release_id = release["id"]
        
        tracks = []
        for medium in release["medium-list"]:
            for disc_match in medium["disc-list"]:
                if disc_match["id"] == disc.id:
                    for track in medium["track-list"]:
                        tracks.append({
                            "number": str(track["number"]),
                            "title": track["recording"]["title"],
                            "artist": artist,
                            "album": album,
                            "date": date
                        })
                    return {
                        "release_id": release_id,
                        "artist": artist, 
                        "album": album, 
                        "date": date, 
                        "tracks": tracks
                    }
    except (musicbrainzngs.ResponseError, KeyError, IndexError) as e:
        print(f"MusicBrainz lookup failed or no match found: {e}", flush=True)
    return None

def print_toc(disc, metadata):
    """Display the album details and complete Table of Contents prior to ripping."""
    total_tracks = disc.last_track - disc.first_track + 1
    print("\n" + "="*55, flush=True)
    print("           DISC IDENTIFIED - RIPPING QUEUED            ", flush=True)
    print("="*55, flush=True)
    print(f"MusicBrainz DiscID: {disc.id}", flush=True)
    print(f"Total Tracks      : {total_tracks}", flush=True)
    
    if metadata:
        print(f"Artist            : {metadata['artist']}", flush=True)
        print(f"Album             : {metadata['album']}", flush=True)
        print(f"Release Year      : {metadata['date']}", flush=True)
        print("-" * 55, flush=True)
        print("Tracklist to be ripped:", flush=True)
        for track in metadata["tracks"]:
            track_num = str(track['number']).zfill(2)
            print(f"  {track_num}. {track['title']}", flush=True)
    else:
        print("Status            : [UNKNOWN ALBUM - NO MUSICBRAINZ MATCH]", flush=True)
        print("-" * 55, flush=True)
        print("Raw Table of Contents (Fallback):", flush=True)
        for i in range(disc.first_track, disc.last_track + 1):
            print(f"  {i:02d}. TRACK_{i:02d}.flac", flush=True)
    print("="*55 + "\n", flush=True)

def download_cover_art(release_id, out_dir):
    """Download the front cover art from Cover Art Archive and save as folder.jpg."""
    if not release_id:
        return
    
    print("Checking Cover Art Archive for front cover...", flush=True)
    try:
        img_data = musicbrainzngs.get_image(release_id, "front")
        cover_path = os.path.join(out_dir, "folder.jpg")
        with open(cover_path, "wb") as f:
            f.write(img_data)
        print(f"Success! Album art saved to: {cover_path}", flush=True)
    except musicbrainzngs.ResponseError as e:
        print(f"No front cover art found in Cover Art Archive for this release (or network error): {e}", flush=True)
    except Exception as e:
        print(f"Could not save album art: {e}", flush=True)

def tag_flac(filepath, track_meta, out_dir):
    """Write native Vorbis comments and embed cover artwork into the FLAC file."""
    audio = mutagen.flac.FLAC(filepath)
    if track_meta:
        audio["title"] = track_meta["title"]
        audio["artist"] = track_meta["artist"]
        audio["album"] = track_meta["album"]
        audio["tracknumber"] = track_meta["number"]
        audio["date"] = str(track_meta["date"])
    else:
        audio["title"] = os.path.splitext(os.path.basename(filepath))[0]
    
    cover_path = os.path.join(out_dir, "folder.jpg")
    if os.path.exists(cover_path):
        try:
            pic = Picture()
            pic.type = 3  # Type 3 represents the "Cover (front)" image
            pic.mime = "image/jpeg"
            pic.desc = "Front Cover"
            with open(cover_path, "rb") as f:
                pic.data = f.read()
            audio.add_picture(pic)
        except Exception as e:
            print(f"Warning: Could not embed artwork into {os.path.basename(filepath)}: {e}", flush=True)

    audio.save()

def rip_and_encode(disc, metadata):
    """Two-stage pipeline: continuous high-speed WAV ripping followed by batch FLAC encoding."""
    total_tracks = disc.last_track - disc.first_track + 1

    if metadata:
        safe_artist = "".join(c for c in metadata["artist"] if c not in "/\\:*?\"<>|")
        safe_album = "".join(c for c in metadata["album"] if c not in "/\\:*?\"<>|")
        out_dir = os.path.join(OUTPUT_BASE_DIR, f"{safe_artist} - {safe_album}")
        
        send_notification(
            title="💿 CD Rip Started",
            message=f"Ripping {total_tracks} tracks from '{metadata['album']}' by {metadata['artist']} in Continuous High-Speed mode.",
            tags="cd,musical_score"
        )
    else:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = os.path.join(OUTPUT_BASE_DIR, f"UNKNOWN_{timestamp}")
        
        send_notification(
            title="⚠️ Unknown CD Ripping",
            message=f"No MusicBrainz match found. Ripping {total_tracks} raw tracks in Continuous High-Speed mode.",
            priority="high",
            tags="cd,question"
        )

    os.makedirs(out_dir, exist_ok=True)
    print(f"Target directory created: {out_dir}", flush=True)

    if metadata and "release_id" in metadata:
        download_cover_art(metadata["release_id"], out_dir)

    # =========================================================
    # STAGE 1: CONTINUOUS HIGH-SPEED AUDIO EXTRACTION
    # =========================================================
    print("\n" + "="*55, flush=True)
    print("      STAGE 1: CONTINUOUS HIGH-SPEED RIPPING      ", flush=True)
    print("="*55, flush=True)

    wav_files = []
    for i in range(disc.first_track, disc.last_track + 1):
        temp_wav = os.path.join(out_dir, f"temp_track_{i:02d}.wav")
        wav_files.append((i, temp_wav))
        
        print(f"\n[Track {i:02d}/{total_tracks:02d}] Ripping audio from disc...", flush=True)
        
        # -Y: Fast/Safe verification mode (skips slow intra-read verification for maximum speed)
        # Removed "-q" so you can see live progress, and removed "-X" to prevent false aborts!
        subprocess.run(
            ["cdparanoia", "-Y", "-d", DEVICE, str(i), temp_wav], 
            check=True
        )
        print(f"\n  -> Track {i:02d} ripped successfully!", flush=True)
        send_notification(
            title="💿 Track Ripped",
            message=f"Ripped track {i:02d} of {total_tracks:02d} from '{metadata['album']}' by {metadata['artist']} in Continuous High-Speed mode.",
            tags="cd,musical_score"
        )

    # Eject the disc immediately so the user can insert the next one!
    print("\n" + "-"*55, flush=True)
    print("Audio extraction complete! Ejecting disc while FLAC encoding finishes in the background...", flush=True)
    print("-" * 55, flush=True)
    subprocess.run(["eject", DEVICE], check=False)

    # =========================================================
    # STAGE 2: BATCH FLAC ENCODING & TAGGING
    # =========================================================
    print("\n" + "="*55, flush=True)
    print("      STAGE 2: BATCH ENCODING & TAGGING           ", flush=True)
    print("="*55, flush=True)

    for i, temp_wav in wav_files:
        if metadata and (i - disc.first_track) < len(metadata["tracks"]):
            track_meta = metadata["tracks"][i - disc.first_track]
            safe_title = "".join(c for c in track_meta["title"] if c not in "/\\:*?\"<>|")
            final_flac = os.path.join(out_dir, f"{i:02d} - {safe_title}.flac")
        else:
            track_meta = None
            final_flac = os.path.join(out_dir, f"TRACK_{i:02d}.flac")

        print(f"Compressing & Tagging: {os.path.basename(final_flac)}", flush=True)
        
        # Encode WAV to FLAC and delete temporary WAV file automatically
        subprocess.run(["flac", "--silent", "--delete-input-file", temp_wav, "-o", final_flac], check=True)
        
        # Apply native Vorbis metadata tags and embed folder.jpg artwork
        tag_flac(final_flac, track_meta, out_dir)

    album_name = metadata['album'] if metadata else f"UNKNOWN_{timestamp}"
    print(f"\nAll {total_tracks} tracks from '{album_name}' successfully encoded and tagged!", flush=True)
    
    send_notification(
        title="✅ CD Rip Complete!",
        message=f"Successfully ripped, encoded, and tagged '{album_name}'. Ready for next disc!",
        tags="white_check_mark,tada"
    )

def check_and_process_disc():
    """Helper function to check drive and immediately process if an audio CD is present."""
    if is_audio_cd(DEVICE):
        print("\n[Startup Check] Audio CD already present in drive! Starting immediately...", flush=True)
        try:
            disc = libdiscid.read(DEVICE)
            metadata = get_musicbrainz_metadata(disc)
            print_toc(disc, metadata)
            rip_and_encode(disc, metadata)
            return True
        except Exception as e:
            print(f"Error during ripping pipeline: {e}", flush=True)
            send_notification(
                title="❌ Ripping Error!",
                message=f"Pipeline failed on {DEVICE}: {str(e)}",
                priority="high",
                tags="x,skull"
            )
    return False

def listen_for_discs():
    """Event-driven hardware monitoring with an instant startup check."""
    # 1. Immediately check if a disc is ALREADY in the drive before waiting for new events!
    print(f"Checking {DEVICE} for existing media...", flush=True)
    check_and_process_disc()

    # 2. Start listening for future disc insertions using your exact working 12:41 logic
    context = pyudev.Context()
    monitor = pyudev.Monitor.from_netlink(context)
    monitor.filter_by(subsystem='block')

    print(f"\nListening for optical media events on {DEVICE}...", flush=True)
    for device in iter(monitor.poll, None):
        if device.action == 'change' and device.device_node == DEVICE:
            if device.get('ID_CDROM_MEDIA') == '1':
                print("\nDisc physical spin-up detected! Identifying media...", flush=True)
                time.sleep(4) 
                check_and_process_disc()

if __name__ == "__main__":
    listen_for_discs()