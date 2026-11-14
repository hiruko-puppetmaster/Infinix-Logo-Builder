# Infinix Hot 50 4G (X6882) Custom `logo.bin` Builder

Automated GitHub Actions workflow and Python tool to safely replace the boot splash screen (`Block 00` and `Block 38`) inside the MediaTek `logo.bin` partition without shifting or corrupting the `cert1` and `cert2` signatures.

## Included Files
- `logo.bin` — Stock MediaTek `logo` partition dump (`logo` + `cert1` + `cert2`).
- `custom_logo.png` — Nothing-style `1080x2460` Infinix splash screen (cleaned of JPEG background artifacts for optimal zlib compression).
- `scripts/modify_logo.py` — Unpacks, replaces `Block 00` and `Block 38`, preserves all other 59 blocks bit-for-bit, verifies offsets, and ensures `cert1` (`0x15c7e0`) and `cert2` (`0x15d0b0`) stay at their exact byte positions.
- `.github/workflows/build_logo.yml` — Runs automatically on push or manual trigger (`workflow_dispatch`) and uploads `logo_modified.bin` (full 24 MB partition image) and `logo_fastboot.bin` (trimmed 1.43 MB image).

## Quick Push to GitHub
```bash
git init
git add .
git commit -m "Initial commit: Infinix Nothing-style logo.bin builder"
git branch -M main
git remote add origin https://github.com/hiruko-puppetmaster/Infinix-Logo-Builder.git
git push -u origin main
```

## Flashing Instructions
After the GitHub Action finishes, download **`infinix-logo-package`** from the workflow run artifacts:
```bash
adb reboot bootloader
fastboot flash logo logo_modified.bin
fastboot reboot
```
*(If your device uses A/B slots, run `fastboot flash logo_a logo_modified.bin` and `fastboot flash logo_b logo_modified.bin`.)*
