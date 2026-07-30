#!/usr/bin/env python3
import os
import subprocess
import time
from datetime import datetime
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

# Initialize MusicBrainz API client
musicbrainzngs.set_useragent(USER_AGENT_APP, USER_AGENT_VERSION, USER_AGENT_CONTACT)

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
        print(f"Querying MusicBrainz for DiscID: {disc.id}...")
        result = musicbrainzngs.get_releases_by_discid(
            disc.id, 
            includes=["artists", "recordings"]
        )
        # Select the first matching album release
        release = result["disc"]["release-list"][0]
        
        artist = release["artist-credit"][0]["artist"]["name"]
        album = release["title"]
        date = release.get("date", "Unknown Year")
        release_id = release["id"]
        
        # Map track metadata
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
        print(f"MusicBrainz lookup failed or no match found: {e}")
    return None

def print_toc(disc, metadata):
    """Display the album details and complete Table of Contents prior to ripping."""
    total_tracks = disc.last_track - disc.first_track + 1
    print("\n" + "="*55)
    print("           DISC IDENTIFIED - RIPPING QUEUED            ")
    print("="*55)
    print(f"MusicBrainz DiscID: {disc.id}")
    print(f"Total Tracks      : {total_tracks}")
    
    if metadata:
        print(f"Artist            : {metadata['artist']}")
        print(f"Album             : {metadata['album']}")
        print(f"Release Year      : {metadata['date']}")
        print("-" * 55)
        print("Tracklist to be ripped:")
        for track in metadata["tracks"]:
            # Format track number to always display as 2 digits (e.g., 01, 02)
            track_num = str(track['number']).zfill(2)
            print(f"  {track_num}. {track['title']}")
    else:
        print("Status            : [UNKNOWN ALBUM - NO MUSICBRAINZ MATCH]")
        print("-" * 55)
        print("Raw Table of Contents (Fallback):")
        for i in range(disc.first_track, disc.last_track + 1):
            print(f"  {i:02d}. TRACK_{i:02d}.flac")
    print("="*55 + "\n")

def download_cover_art(release_id, out_dir):
    """Download the front cover art from Cover Art Archive and save as folder.jpg."""
    if not release_id:
        return
    
    print("Checking Cover Art Archive for front cover...")
    try:
        # Fetch raw image bytes for the front cover
        img_data = musicbrainzngs.get_image(release_id, "front")
        cover_path = os.path.join(out_dir, "folder.jpg")
        with open(cover_path, "wb") as f:
            f.write(img_data)
        print(f"Success! Album art saved to: {cover_path}")
    except musicbrainzngs.ResponseError as e:
        print(f"No front cover art found in Cover Art Archive for this release (or network error): {e}")
    except Exception as e:
        print(f"Could not save album art: {e}")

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
        # Fallback: Tag the title with the basic filename if metadata is missing
        audio["title"] = os.path.splitext(os.path.basename(filepath))[0]
    
    # Embed folder.jpg into the FLAC file if we downloaded it successfully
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
            print(f"Warning: Could not embed artwork into {os.path.basename(filepath)}: {e}")

    audio.save()

def rip_and_encode(disc, metadata):
    """Rip tracks to WAV via cdparanoia, encode to FLAC, apply tags, and clean up."""
    if metadata:
        # Sanitize strings to remove invalid folder/file characters
        safe_artist = "".join(c for c in metadata["artist"] if c not in "/\\:*?\"<>|")
        safe_album = "".join(c for c in metadata["album"] if c not in "/\\:*?\"<>|")
        out_dir = os.path.join(OUTPUT_BASE_DIR, f"{safe_artist} - {safe_album}")
    else:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = os.path.join(OUTPUT_BASE_DIR, f"UNKNOWN_{timestamp}")

    os.makedirs(out_dir, exist_ok=True)
    print(f"Ripping target directory: {out_dir}")

    # Attempt to download cover art right after creating the album folder
    if metadata and "release_id" in metadata:
        download_cover_art(metadata["release_id"], out_dir)

    total_tracks = disc.last_track - disc.first_track + 1
    for i in range(disc.first_track, disc.last_track + 1):
        temp_wav = os.path.join(out_dir, f"temp_track_{i:02d}.wav")
        
        if metadata and (i - disc.first_track) < len(metadata["tracks"]):
            track_meta = metadata["tracks"][i - disc.first_track]
            safe_title = "".join(c for c in track_meta["title"] if c not in "/\\:*?\"<>|")
            final_flac = os.path.join(out_dir, f"{i:02d} - {safe_title}.flac")
        else:
            track_meta = None
            final_flac = os.path.join(out_dir, f"TRACK_{i:02d}.flac")

        print(f"\n--- Processing Track {i}/{total_tracks} ---")
        
        # 1. Rip audio track from CD to temporary WAV using cdparanoia
        subprocess.run(["cdparanoia", "-q", "-d", DEVICE, str(i), temp_wav], check=True)

        # 2. Encode WAV to FLAC and automatically delete the temporary WAV
        subprocess.run(["flac", "--silent", "--delete-input-file", temp_wav, "-o", final_flac], check=True)

        # 3. Apply Metadata Tags & Embed Artwork
        tag_flac(final_flac, track_meta, out_dir)
        print(f"Finished: {os.path.basename(final_flac)}")

    print("\nAll tracks successfully ripped and tagged! Ejecting disc...")
    subprocess.run(["eject", DEVICE])

def listen_for_discs():
    """Event-driven hardware monitoring using udev (no CPU polling loop)."""
    context = pyudev.Context()
    monitor = pyudev.Monitor.from_netlink(context)
    monitor.filter_by(subsystem='block')

    print(f"Listening for optical media events on {DEVICE}...")
    for device in iter(monitor.poll, None):
        # Trigger when a change occurs on our CD-ROM drive
        if device.action == 'change' and device.device_node == DEVICE:
            # ID_CDROM_MEDIA == '1' confirms a disc is physically present
            if device.get('ID_CDROM_MEDIA') == '1':
                print("\nDisc physical spin-up detected! Identifying media...")
                # Allow 4 seconds for the external laser to settle and read the TOC
                time.sleep(4) 
                
                if is_audio_cd(DEVICE):
                    print("Audio CD verified. Initiating MusicBrainz lookup...")
                    try:
                        disc = libdiscid.read(DEVICE)
                        metadata = get_musicbrainz_metadata(disc)
                        
                        # Present Table of Contents and album info prior to ripping
                        print_toc(disc, metadata)
                        
                        rip_and_encode(disc, metadata)
                    except Exception as e:
                        print(f"Error during ripping pipeline: {e}")
                else:
                    print("Data CD or non-audio media detected. Ignoring.")

if __name__ == "__main__":
    listen_for_discs()