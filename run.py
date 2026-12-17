"""Run the complete local application: python run.py (Python 3.11–3.13)."""
import argparse
import hashlib
import os
import platform
from pathlib import Path
import subprocess
import sys
import venv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--backend', choices=('cpu', 'coreml'), default='cpu')
    parser.add_argument('--data', help='Override the backend-specific local data directory')
    args = parser.parse_args()
    if args.backend == 'coreml' and (platform.system(), platform.machine()) != ('Darwin', 'arm64'):
        parser.error('Core ML requires native arm64 Python on Apple Silicon (not Rosetta).')
    if not (3, 11) <= sys.version_info[:2] < (3, 14):
        parser.error('Use Python 3.11–3.13; Python 3.12 is recommended for this baseline.')
    root = Path(__file__).resolve().parent
    os.chdir(root)
    environment = root / '.venv'
    interpreter = environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not interpreter.exists():
        print('[1/4] Creating an isolated Python environment...', flush=True)
        venv.EnvBuilder(with_pip=True).create(environment)
    venv_arch = subprocess.check_output([str(interpreter), '-c', 'import platform; print(platform.machine())'], text=True).strip()
    if venv_arch != platform.machine():
        parser.error('Existing .venv has a different architecture. Move it aside and rerun.')
    requirements = 'requirements-apple.txt' if args.backend == 'coreml' else 'requirements-tested.txt'
    fingerprint = hashlib.sha256((root / 'requirements-tested.txt').read_bytes()
                                 + (root / requirements).read_bytes()
                                 + (root / 'pyproject.toml').read_bytes()
                                 + str(sys.version_info[:2]).encode() + venv_arch.encode()).hexdigest()
    marker = environment / '.faceid-installed'
    if not marker.exists() or marker.read_text() != fingerprint:
        print('[2/4] Installing application dependencies (first run may take a few minutes)...', flush=True)
        subprocess.run([str(interpreter), '-m', 'pip', 'install', '-r', requirements], check=True)
        subprocess.run([str(interpreter), '-m', 'pip', 'install', '-e', '.', '--no-deps'], check=True)
        marker.write_text(fingerprint)
    print('[3/4] Verifying or downloading recognition models...', flush=True)
    subprocess.run([str(interpreter), '-m', 'face_research.cli', 'models'], check=True)
    print('[4/4] Starting FaceID. Keep this terminal open; Ctrl+C stops the engine.', flush=True)
    command = [str(interpreter), '-m', 'face_research.cli', 'serve', '--port', str(args.port), '--backend', args.backend]
    if args.data:
        command.extend(['--data', args.data])
    if not args.no_browser:
        command.append('--open')
    subprocess.run(command, check=True)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nFaceID stopped.')
    except (OSError, subprocess.CalledProcessError) as error:
        print(f'\nFaceID could not start: {error}', file=sys.stderr)
        print('Check the error above, Python installation and internet connection, then run python run.py again.', file=sys.stderr)
        sys.exit(1)
