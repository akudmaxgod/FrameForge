"""Check the installed local components without accessing user settings."""
import argparse
from pathlib import Path


def verify(root, full=True):
    from .components import face_status, voice_status
    root = Path(root).resolve()
    components = {'voice': voice_status(root, full), 'faces': face_status(root, verify=full)}
    broken = [name for name, state in components.items() if state['status'] == 'broken']
    if broken:
        raise RuntimeError('Verify or reinstall components: '+', '.join(broken))
    return sum(state['status'] == 'installed' for state in components.values())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--quick', action='store_true')
    args = parser.parse_args()
    print(f'Verified components: {verify(Path(__file__).resolve().parents[1], full=not args.quick)}')


if __name__ == '__main__':
    main()
