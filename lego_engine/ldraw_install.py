"""Install a verified official LDraw snapshot into a persistent directory."""
from hashlib import sha256
from pathlib import Path
from shutil import rmtree
from urllib.request import Request, urlopen
from zipfile import ZipFile

RELEASE = '2026-12'
# Our own copy of the official archive: LDraw replaces its file at each release.
SOURCE = ('https://github.com/erland/mcp-lego-construction-engine/releases/download/'
          f'ldraw-{RELEASE}/complete.zip')
CHECKSUM = 'ea08ea22ee337f6a6f4175e79c739fea64d68f971e8802dae465e20d626837df'
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024


def _complete(path: Path) -> bool:
    return ((path / 'LDConfig.ldr').is_file() and (path / 'parts').is_dir() and (path / 'p').is_dir())


def install(directory: Path, archive: Path | None = None) -> Path:
    """Return the versioned library root, reusing an existing verified install."""
    import fcntl  # The managed installer is used by the Linux container.

    directory.mkdir(parents=True, exist_ok=True)
    target = directory / RELEASE
    marker = '.construction-engine-sha256'
    with (directory / '.install.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if target.exists():
            stamp = target / marker
            if _complete(target) and stamp.is_file() and stamp.read_text(encoding='ascii').strip() == CHECKSUM:
                return target
            raise ValueError(f'Invalid managed LDraw library at {target}')
        staging = directory / f'.installing-{RELEASE}'
        if staging.exists():
            rmtree(staging)
        staging.mkdir()
        try:
            if archive is None:
                archive = staging / 'complete.zip'
                request = Request(SOURCE, headers={'User-Agent': 'LEGO-Construction-Engine/1.0'})
                with urlopen(request, timeout=60) as response, archive.open('wb') as output:
                    count = 0
                    while chunk := response.read(1024 * 1024):
                        count += len(chunk)
                        if count > MAX_ARCHIVE_BYTES:
                            raise ValueError('LDraw archive exceeds its size limit')
                        output.write(chunk)
            with archive.open('rb') as source:
                digest = sha256()
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk)
                if digest.hexdigest() != CHECKSUM:
                    raise ValueError(f'Unexpected checksum for LDraw {RELEASE}')
                source.seek(0)
                with ZipFile(source) as packaged:
                    packaged.extractall(staging)
            unpacked = staging / 'ldraw'
            if not _complete(unpacked):
                raise ValueError('The LDraw archive does not contain a complete library')
            (unpacked / marker).write_text(CHECKSUM + '\n', encoding='ascii')
            unpacked.rename(target)
        finally:
            rmtree(staging)
    return target
