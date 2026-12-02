# Install

One line. Nothing needs to be installed first, not even Python, and no administrator rights are
needed.

**macOS or Linux**: open Terminal and paste

```bash
curl -LsSf https://raw.githubusercontent.com/BryannGan/MIROS/main/install.sh | sh
```

**Windows**: open PowerShell and paste

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/BryannGan/MIROS/main/install.ps1 | iex"
```

It takes a few minutes and about 3 GB, and ends with `Done`. Then open a **new** terminal and
check:

```bash
miros doctor
```

which ends with `everything is in place`. Start with `miros gui`, or try the example first:

```bash
miros example miros-example
miros gui miros-example
```

## What it puts where

1. **uv**, a small program that installs Python packages and Python itself, into `~/.local/bin`.
   If uv is already there, it is used as it is.
2. **MIROS** with its own Python 3.12, the window, the 0D solver (svZeroDSolver) and SeqSeg with
   torch, in an environment of its own that nothing else on the machine shares. The `miros`
   command goes into `~/.local/bin`, which the installer adds to your terminal's search path.
3. **`miros install all`**: the 1D solver (svOneDSolver) into `~/.miros/bin`, and the SeqSeg
   weights for aorta CT and MR (230 MB) into `~/.miros/models`. On Windows and Linux with an
   NVIDIA graphics card it also installs the torch that uses it; on a Mac with Apple silicon
   torch uses its GPU anyway.

On Windows, `~` is your user folder, `C:\Users\<you>`.

## Update

Run the same line again.

## Remove

```bash
uv tool uninstall miros && rm -rf ~/.miros                            # macOS, Linux
```

```powershell
uv tool uninstall miros; Remove-Item -Recurse -Force $HOME\.miros     # Windows
```

## If something fails

The installer says which step failed and why. Run it again first: a dropped download is the
usual cause. If it fails the same way, [Troubleshooting](troubleshooting.md) lists the messages
and what to do about each.

Working on the MIROS code itself is set up differently; see [Development](development.md).
