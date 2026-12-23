#!/usr/bin/env python3
"""更新 macOS .app 的 Info.plist 标题/名称并重新 ad-hoc 签名"""
import argparse
import plistlib
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('app', help='path to .app bundle')
    parser.add_argument('--name', required=True, help='CFBundleName / CFBundleDisplayName')
    parser.add_argument('--bundle-id', required=True, help='CFBundleIdentifier')
    parser.add_argument('--version', default='1.0.0')
    parser.add_argument('--executable', default=None, help='keep CFBundleExecutable (optional)')
    args = parser.parse_args()

    app_path = Path(args.app)
    plist_path = app_path / 'Contents' / 'Info.plist'
    with open(plist_path, 'rb') as f:
        info = plistlib.load(f)

    info['CFBundleName'] = args.name
    info['CFBundleDisplayName'] = args.name
    info['CFBundleIdentifier'] = args.bundle_id
    info['CFBundleShortVersionString'] = args.version
    info['CFBundleVersion'] = args.version
    info['NSHighResolutionCapable'] = True
    info['LSMinimumSystemVersion'] = '10.15'
    if args.executable:
        info['CFBundleExecutable'] = args.executable

    with open(plist_path, 'wb') as f:
        plistlib.dump(info, f)

    subprocess.run(
        ['codesign', '--force', '--deep', '--sign', '-', str(app_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print(f'Updated {app_path}: {args.name} ({args.bundle_id}) v{args.version}')


if __name__ == '__main__':
    main()
