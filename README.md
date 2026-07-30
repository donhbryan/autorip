# Debian Automated FLAC CD Ripper & Tagger

An event-driven, headless Linux CD ripping pipeline designed for Debian-based systems. The service runs quietly in the background with zero CPU polling, automatically sensing when an audio CD is inserted into an optical drive. 

It queries MusicBrainz for album metadata, downloads cover art from the Cover Art Archive, rips bit-perfect audio using `cdparanoia`, encodes to FLAC with native Vorbis comments and embedded artwork, sends mobile push notifications via `ntfy.sh`, and ejects the disc when finished.

---

## Features

* **Event-Driven Hardware Monitoring:** Uses `pyudev` to listen for Linux kernel netlink events. The script remains dormant until a physical disc spin-up is detected.
* **Pre-Rip Table of Contents (TOC) Display:** Reads the disc's TOC using `libdiscid` and generates a staging banner with artist, album, and track listings before audio ripping begins.
* **Bit-Perfect Audio Ripping:** Uses `cdparanoia` with built-in scratch, jitter, and error correction to ensure clean WAV extraction.
* **Automated Tagging & Artwork:** Queries the MusicBrainz API for track names, release years, and track numbers. Automatically downloads the front cover from the Cover Art Archive, saves it as `folder.jpg`, and embeds it directly into each FLAC file as a native Front Cover picture block.
* **Smart Fallback:** If an inserted CD is not found in the MusicBrainz database, the script creates an `UNKNOWN_[TIMESTAMP]` directory and rips the disc using sequential `TRACK_XX.flac` filenames.
* **Mobile & Desktop Push Notifications:** Sends instant alerts (Rip Started, Rip Completed, or Error) to your phone or desktop via lightweight `ntfy.sh` webhooks—no API keys required.
* **Headless Boot Service:** Easily configures as a `systemd` system service to run automatically on boot.

---

## Prerequisites

### 1. System Dependencies
Install the required audio tools and C-library development headers using `apt` or `nala`:

```bash
sudo apt update
sudo apt install cdparanoia flac eject python3-dev libdiscid-dev build-essential